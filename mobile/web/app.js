/* 데일리 갤러리 모바일 — 맥이 암호화해 올린 자료를 받아 이 폰의 열쇠로 푼다. 주소의 # 뒤가 화면 이름이라 뒤로 가기가 그대로 된다 */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var view = $("view");
  var data = {};            // 받은 자료: market, feed, bodies, notes, todo, news, news-<날짜>, briefs, brief-<날짜>
  var saved = false;        // 인터넷이 안 돼서 저장해 둔 자료를 보고 있는지
  var ui = { filter: "new", ch: "", q: "", shown: 30, scroll: {}, find: "", topic: "", typed: "", week: "", now: "", todo: "", day: "" };
  var route = "";

  // ------------------------------------------------------------ 도우미
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function link(u) { return /^https?:\/\//i.test(u || "") ? esc(u) : "#"; }
  function out(u) { return ' href="' + link(u) + '" target="_blank" rel="noopener noreferrer"'; }
  function cls(v) { return v > 0 ? "up" : v < 0 ? "dn" : "fl"; }
  function fmt(v, d) { return v == null || isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function sign(v) { return v > 0 ? "+" : v < 0 ? "−" : ""; }
  function pct(v) { return v == null || isNaN(v) ? "—" : sign(v) + Math.abs(v).toFixed(2) + "%"; }
  function when(iso, withTime) {
    var d = new Date(iso); if (!iso || isNaN(d)) return "";
    var o = { month: "long", day: "numeric" };
    if (withTime) { o.hour = "2-digit"; o.minute = "2-digit"; o.hour12 = false; }
    return d.toLocaleString("ko-KR", o);
  }
  function dayName(s) { var d = new Date(s + "T00:00:00"); return isNaN(d) ? s : d.toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short" }); }
  function hm(iso) { var d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }); }
  function ago(iso) {
    var m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (isNaN(m)) return ""; if (m < 1) return "방금"; if (m < 60) return m + "분 전"; if (m < 1440) return Math.floor(m / 60) + "시간 전";
    return when(iso);
  }

  // ------------------------------------------------------------ 열쇠 · 암호 풀기 (publish.py의 seal과 짝)
  var LS_KEY = "dailyGalleryMobile.key", keys = null;
  var bytes = function (t) { return new TextEncoder().encode(t); };
  function setKey(text) {
    var raw = Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), function (c) { return c.charCodeAt(0); });
    var hkdf = function (info) { return { name: "HKDF", hash: "SHA-256", salt: bytes("daily-gallery-mobile"), info: bytes(info) }; };
    return crypto.subtle.importKey("raw", raw, "HKDF", false, ["deriveKey"]).then(function (k) {
      return Promise.all([
        crypto.subtle.deriveKey(hkdf("enc"), k, { name: "AES-CBC", length: 256 }, false, ["encrypt", "decrypt"]),
        crypto.subtle.deriveKey(hkdf("mac"), k, { name: "HMAC", hash: "SHA-256", length: 256 }, false, ["sign", "verify"])
      ]);
    }).then(function (k) { keys = { enc: k[0], mac: k[1] }; });
  }
  function fail(msg, kind) { var e = new Error(msg); e.kind = kind; return e; }
  function open(name, buf) {
    var all = new Uint8Array(buf), body = all.subarray(0, all.length - 32), tag = all.subarray(all.length - 32), head = bytes(name + "\0");
    if (all.length < 68 || String.fromCharCode.apply(null, all.subarray(0, 4)) !== "DGM1") return Promise.reject(fail("자료가 깨졌어요", "data"));
    var signed = new Uint8Array(head.length + body.length); signed.set(head); signed.set(body, head.length);
    return crypto.subtle.verify("HMAC", keys.mac, tag, signed).then(function (ok) {
      if (!ok) throw fail("열쇠가 맞지 않아요", "key");
      return crypto.subtle.decrypt({ name: "AES-CBC", iv: body.subarray(4, 20) }, keys.enc, body.subarray(20));
    }).then(function (zip) {
      return new Response(new Blob([zip]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
    });
  }

  function join(a, b) { var o = new Uint8Array(a.length + b.length); o.set(a); o.set(b, a.length); return o; }
  function seal(name, value) {
    var iv = crypto.getRandomValues(new Uint8Array(16)), body;
    return new Response(new Blob([JSON.stringify(value)]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer().then(function (zip) {
      return crypto.subtle.encrypt({ name: "AES-CBC", iv: iv }, keys.enc, zip);
    }).then(function (ct) {
      body = join(join(bytes("DGM1"), iv), new Uint8Array(ct));
      return crypto.subtle.sign("HMAC", keys.mac, join(bytes(name + "\0"), body));
    }).then(function (tag) { return join(body, new Uint8Array(tag)); });
  }

  // ------------------------------------------------------------ 폰에서 누른 동작 (맥이 켜지면 inbox.py가 반영)
  var LS_OUT = "dailyGalleryMobile.out", outbox = [], sending = false, sendErr = "";
  try { outbox = JSON.parse(localStorage.getItem(LS_OUT) || "[]"); } catch (e) {}
  function keepOut() { localStorage.setItem(LS_OUT, JSON.stringify(outbox)); }
  function canAct() { return !!(data.cfg && data.cfg.token); }
  function target(a) { return a.op === "note" || a.op === "todo-add" ? "" : a.op === "todo-done" ? "t:" + a.todo : /^watch/.test(a.op) ? "w:" + a.symbol : a.op + ":" + a.video; }
  function act(a, said) {
    var rnd = [].map.call(crypto.getRandomValues(new Uint8Array(4)), function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
    a.id = Date.now() + "-" + rnd;
    // 아직 안 보낸 같은 버튼은 마지막 것만 남긴다
    if (target(a)) outbox = outbox.filter(function (o) { return o.sent || target(o) !== target(a); });
    outbox.push(a); keepOut(); toast(said); keep(function () { redraw(); }); flush();
  }
  /** 같은 대상에 마지막으로 누른, 아직 맥에 반영되지 않은 동작 */
  function waiting(t) { for (var i = outbox.length - 1; i >= 0; i--) if (target(outbox[i]) === t) return outbox[i]; return null; }
  function isSeen(v) { var a = waiting("seen:" + v.id); return a ? a.on : !!v.watched; }
  function isLiked(v) { var a = waiting("like:" + v.id); return a ? a.on : !!v.liked; }
  function watchOf(m) {
    var l = ((data.market.config.watch || {})[m] || []).filter(function (w) { var a = waiting("w:" + w.symbol); return !a || a.op !== "watch-remove"; });
    outbox.forEach(function (a) {
      if (a.op === "watch-add" && a.market === m && waiting("w:" + a.symbol) === a && !l.some(function (w) { return w.symbol === a.symbol; })) l.push({ symbol: a.symbol, name: a.name, wait: 1 });
    });
    return l;
  }
  function inWatch(s) { return ["kr", "us", "fx", "cr"].filter(function (m) { return watchOf(m).some(function (w) { return w.symbol === s; }); })[0] || ""; }
  function marketOf(s) {
    var q = Q(s);
    return inWatch(s) || (/^\d{6}\.K[SQ]$/.test(s) ? "kr" : /^KRW-/.test(s) ? "cr" : /=[FX]$/.test(s) ? "fx" : /^[A-Z]{1,5}(-[A-Z])?$/.test(s) && q && q.cur === "USD" ? "us" : "");
  }
  function toggleWatch(s, name, m) {
    if (inWatch(s)) act({ op: "watch-remove", market: inWatch(s), symbol: s, name: name }, "관심종목에서 뺐어요");
    else act({ op: "watch-add", market: m, symbol: s, name: name }, "관심종목에 넣었어요");
  }

  /** 못 보낸 동작을 하나씩 차례로 GitHub 보관함에 넣는다 */
  function flush() {
    var a = outbox.filter(function (o) { return !o.sent; })[0];
    if (!a || sending || !canAct() || !keys) return;
    sending = true;
    var name = "act-" + a.id, c = data.cfg, tries = 0;
    seal(name, a).then(function put(blob) {
      return fetch(c.api + "/repos/" + c.repo + "/contents/" + name + ".bin", {
        method: "PUT", headers: { Authorization: "Bearer " + c.token, Accept: "application/vnd.github+json" },
        body: JSON.stringify({ message: "폰에서 보냄", content: btoa(String.fromCharCode.apply(null, blob)) })
      }).then(function (r) {
        if (r.status === 409 && ++tries < 4) return new Promise(function (ok) { setTimeout(ok, 700 * tries); }).then(function () { return put(blob); });
        if (r.ok || r.status === 422) return;  // 422: 응답을 못 받았을 뿐 이미 들어간 경우
        throw fail(/^40[134]$/.test(r.status) ? "보내기 토큰이 만료됐거나 막혔어요. 맥에서 토큰을 새로 넣어 주세요." : "GitHub이 받지 않았어요 (" + r.status + ")", "send");
      });
    }).then(function () { a.sent = true; sendErr = ""; keepOut(); sending = false; keep(function () { redraw(); }); status(); flush(); }, function (e) {
      sending = false; sendErr = e.kind === "send" ? e.message : ""; status();  // 인터넷 문제면 다음에 열 때 다시 보낸다
    });
  }
  /** 맥이 알려 준 결과로 보관함을 정리한다 */
  function settle() {
    var done = (data.cfg && data.cfg.done) || {}, bad = [];
    var left = outbox.filter(function (a) {
      if (!(a.id in done)) return true;
      if (done[a.id]) bad.push((a.name || (a.text || "").slice(0, 20) || "표시") + ": " + done[a.id]);
      return false;
    });
    if (left.length !== outbox.length) { outbox = left; keepOut(); }
    if (bad.length) toast("맥에서 반영하지 못했어요. " + bad.join(" / "), 8000);
  }
  var toastT;
  function toast(msg, ms) { var t = $("toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(function () { t.classList.remove("on"); }, ms || 2600); }

  // 아이디어 적는 창
  var srcs = [], src = null;
  function ideaBtn(s, label) {  // s = 출처. 버튼에는 번호만 달아 둔다
    if (!canAct()) return "";
    srcs.push(s);
    return '<button type="button" class="' + (label ? "more" : "plus") + '" data-idea="' + (srcs.length - 1) + '"' + (label ? ">" + label : ' aria-label="아이디어로 담기: ' + esc(s.source_title) + '"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>') + "</button>";
  }
  function newsSrc(a, by) { return { source_type: "free", source_title: (by ? by + " · " : "") + a.title, source_url: a.url }; }
  $("sh-no").onclick = function () { $("sheet").close(); };
  $("sh-ok").onclick = function () {
    var t = $("sh-text").value.trim(); if (!t) { $("sh-text").focus(); return; }
    $("sheet").close();
    act(Object.assign({ op: "note", text: t, remind_on: $("sh-date").value, at: new Date().toISOString() }, src), "아이디어를 추가했어요");
  };

  // ------------------------------------------------------------ 받기
  function load(name) {
    return fetch("d/" + name + ".bin", { cache: "no-cache" }).then(function (r) {
      if (r.status === 404) throw fail("아직 올라온 자료가 없어요", "data");
      if (!r.ok) throw fail("받지 못했어요", "net");
      if (name !== "cfg") saved = r.headers.get("X-Saved-Copy") === "1";
      return r.arrayBuffer();
    }).then(function (b) { return open(name, b); }).then(function (j) { data[name] = j; if (name === "market") names(); return j; });
  }

  /** 지금 화면에 필요한 자료를 받아 그린다. 이미 있으면 먼저 그려 두고 뒤에서 새로 받는다 */
  var want = [], draw = function () {}, redraw = function () {}, busy = 0;
  function loadCfg() { return load("cfg").then(function () { settle(); flush(); }).catch(function () {}); }
  function need(first) {
    var here = route, has = want.every(function (n) { return data[n]; });
    if (has) draw(first); else if (first) view.innerHTML = '<p class="empty">불러오는 중…</p>';
    $("reload").classList.add("busy"); busy++;
    return Promise.all(want.map(load).concat(loadCfg())).then(function () { if (route === here) { draw(first && !has); status(); } })
      .catch(function (e) {
        if (e.kind === "key") { keys = null; askKey("열쇠가 바뀌었어요. 맥에서 새 QR을 띄워 다시 연결해 주세요."); return; }
        if (route !== here) return;
        if (!has) view.innerHTML = '<p class="empty">' + esc(e.kind ? e.message : "인터넷에 연결되면 볼 수 있어요") + "</p>";
        status(has ? "새 자료를 받지 못해 먼저 받은 내용을 보여 주고 있어요." : "");
      }).then(function () { if (!--busy) $("reload").classList.remove("busy"); });
  }

  function status(msg) {
    var m = data.market, t = "";
    if (/^(today|invest|q)/.test(route)) {
      t = m && m.updated_at ? (new Date(m.updated_at).toDateString() === new Date().toDateString() ? hm(m.updated_at) : when(m.updated_at, true)) + " 기준" : "";
    } else if (/^feed$/.test(route) && data.feed) t = ago(data.feed.built_at) + " 정리";
    if (!msg && sendErr) msg = sendErr;
    if (!msg && saved) msg = "인터넷이 안 돼서 마지막으로 받은 내용을 보여 주고 있어요.";
    $("stamp").textContent = t;
    $("notice").textContent = msg || ""; $("notice").hidden = !msg;
  }
  function keep(fn) {  // 다시 그려도 펼친 칸·스크롤 자리는 그대로
    var y = scrollY, open = [].map.call(view.querySelectorAll("details"), function (d) { return d.open; });
    var bars = [].map.call(view.querySelectorAll(".strip,.chips"), function (d) { return d.scrollLeft; });
    fn();
    [].forEach.call(view.querySelectorAll("details"), function (d, i) { d.open = !!open[i]; });
    [].forEach.call(view.querySelectorAll(".strip,.chips"), function (d, i) { d.scrollLeft = bars[i] || 0; });
    scrollTo(0, y);
  }

  // ------------------------------------------------------------ 시세 표시
  var NAME = {}, MUL = {}, YIELD = {};
  function names() {
    var c = data.market.config; NAME = {}; MUL = {}; YIELD = {};
    ["indices_kr", "indices_us", "indices_global", "rates_us", "rates_other", "fx", "cmdty", "crypto", "futures_kr"].forEach(function (k) {
      (c[k] || []).forEach(function (x) { NAME[x[0]] = x[1]; if (k === "fx") MUL[x[0]] = x[2]; if (/^rates/.test(k)) YIELD[x[0]] = 1; });
    });
    Object.keys(c.watch || {}).forEach(function (k) { c.watch[k].forEach(function (w) { NAME[w.symbol] = NAME[w.symbol] || w.name; }); });
  }
  function Q(s) { return (data.market && data.market.quotes[s]) || null; }
  function dec(s, v) {
    var q = Q(s), a = Math.abs(v || 0);
    if (q && q.cur === "KRW" && s.charAt(0) !== "^" && !/=X$/.test(s) && a >= 100) return 0;
    if (YIELD[s]) return 2;
    if (a > 0 && a < 0.01) return 8;
    return a >= 1 || a === 0 ? 2 : a >= 0.1 ? 4 : 5;
  }
  function val(s, v) { v = v == null ? null : v * (MUL[s] || 1); return fmt(v, dec(s, v)); }
  function price(s) { var q = Q(s); return q ? val(s, q.p) + (YIELD[s] && q.p != null ? "%" : "") : "—"; }
  function move(s) {
    var q = Q(s); if (!q) return "—";
    if (YIELD[s]) { if (q.ch == null) return "—"; var b = Math.round(q.ch * 100); return sign(b) + Math.abs(b) + "bp"; }
    return pct(q.chp);
  }
  function line(pts, w, h, v, base, klass) {
    if (!pts || pts.length < 2) return '<svg class="' + klass + '" aria-hidden="true"></svg>';
    var all = base == null ? pts : pts.concat(base), lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), r = hi - lo || 1;
    var y = function (p) { return (h - 2 - (p - lo) / r * (h - 4)).toFixed(1); };
    var d = pts.map(function (p, i) { return (i ? "L" : "M") + (i / (pts.length - 1) * w).toFixed(1) + " " + y(p); }).join("");
    return '<svg class="' + klass + " " + cls(v) + '" viewBox="0 0 ' + w + " " + h + '" preserveAspectRatio="none" aria-hidden="true">' +
      (base == null ? "" : '<path class="base" vector-effect="non-scaling-stroke" d="M0 ' + y(base) + "H" + w + '"/>') +
      '<path vector-effect="non-scaling-stroke" d="' + d + '"/></svg>';
  }
  function spark(s) { var q = Q(s) || {}; return line(q.sp, 64, 28, q.ch, q.sk === "d" ? null : q.pc, "sp"); }
  function row(s, name, sub) {
    var q = Q(s) || {}, sig = (data.market.signals || {})[s];
    return '<a class="row" href="#q/' + encodeURIComponent(s) + '"><span class="nm"><b>' + esc(name || NAME[s] || s) + "</b>" + (sub ? "<span>" + esc(sub) + "</span>" : "") +
      (sig ? "<em>" + esc(sig.join(" · ")) + "</em>" : "") + "</span>" + spark(s) +
      '<span class="pr num"><b>' + price(s) + '</b><span class="' + cls(q.ch) + '">' + move(s) + "</span></span></a>";
  }
  function rows(list, sub) { return '<div class="box">' + list.map(function (x) { return row(x[0], x[1], sub ? sub(x) : ""); }).join("") + "</div>"; }
  function newsList(list) {
    return '<div class="box">' + list.map(function (n) {
      return '<div class="line"><a class="art"' + out(n.url) + "><b>" + esc(n.title) + '</b><span class="meta">' + esc([n.nm, n.source, ago(n.t)].filter(Boolean).join(" · ")) + "</span></a>" + ideaBtn(newsSrc(n, n.source)) + "</div>";
    }).join("") + "</div>";
  }

  // ------------------------------------------------------------ 오늘
  function today() {
    var m = data.market, b = m.brief || {}, g = m.morning || {};
    var lines = String(b.headline || "").split(" · ").filter(Boolean);
    var h = '<div class="lead"><span class="meta">' + esc(b.date ? dayName(b.date) + " 시황" : "") + "</span><b>" + esc(lines[0] || "아직 오늘 시황이 없어요") + "</b>" +
      (lines.length > 1 ? "<ul>" + lines.slice(1).map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" : "") + "</div>";
    h += '<div class="strip">' + ["^KS11", "^KQ11", "^GSPC", "^IXIC", "^SOX", "KRW=X", "^TNX", "KRW-BTC", "GC=F", "CL=F"].filter(Q).map(function (s) {
      var q = Q(s);
      return '<a href="#q/' + encodeURIComponent(s) + '"><span>' + esc(NAME[s] || s) + '</span><b class="num">' + price(s) + '</b><i class="num ' + cls(q.ch) + '">' + move(s) + "</i>" +
        line(q.sp, 100, 26, q.ch, null, "sp") + "</a>";
    }).join("") + "</div>";
    if ((b.cards || []).length) h += "<h2>핵심 소식</h2><div class=\"box\">" + b.cards.map(function (c) {
      return '<details><summary><span class="meta">' + esc(c.tag) + "</span><b>" + esc(c.h) + '</b><span class="stat num ' + (c.dir === "up" ? "up" : c.dir === "down" ? "dn" : "") + '">' + esc(c.stat) + "</span></summary><p>" + esc(c.p) + "</p>" + ideaBtn({ source_type: "infographic", source_id: b.date, source_title: b.headline, quote: c.h }, "아이디어로 담기") + "</details>";
    }).join("") + "</div>";
    if ((b.watch || []).length) h += '<h2>오늘 볼 것</h2><dl class="agenda box">' + b.watch.map(function (w) {
      return "<div><dt>" + esc(w[0]) + "</dt><dd>" + esc(w[1]) + "</dd></div>";
    }).join("") + "</dl>";
    var rs = (g.rows || []).filter(function (r) { return r.notes && r.notes.length || r.big; });
    if (rs.length) h += "<h2>내 종목 점검<small>" + esc(g.date ? dayName(g.date) : "") + '</small></h2><div class="box">' + rs.map(function (r) {
      return '<a class="check" href="#q/' + encodeURIComponent(r.s) + '"><span class="hd"><span>' + esc(r.n) + '</span><span class="num ' + cls(r.chp) + '">' + pct(r.chp) + "</span></span><ul>" +
        (r.flow ? "<li>" + esc(r.flow) + "</li>" : "") + r.notes.slice(0, 2).map(function (n) { return "<li>" + esc((n.k === "disc" ? "공시: " : "") + n.t) + "</li>"; }).join("") + "</ul></a>";
    }).join("") + "</div>";
    if (b.date) h += '<a class="more" href="#brief/' + esc(b.date) + '">시황 인포그래픽 보기</a>';
    view.innerHTML = h;
  }

  function brief(day) {
    var list = (data.briefs.items || []).map(function (x) { return x.date; });
    if (list.indexOf(day) < 0) day = list[0];
    if (!day) { view.innerHTML = '<p class="empty">인포그래픽이 아직 없어요</p>'; return; }
    $("title").textContent = dayName(day) + " 시황";
    var old = view.querySelector("iframe"); if (old && old.dataset.day === day) return;
    if (!data["brief-" + day]) load("brief-" + day).then(show, function (e) { if (view.contains(frame)) { frame.remove(); status(e.kind ? e.message : "인포그래픽은 인터넷이 연결되면 볼 수 있어요."); } });
    view.innerHTML = '<iframe class="frame" title="' + esc(dayName(day)) + ' 시황 인포그래픽" sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" data-day="' + esc(day) + '" src="brief.html"></iframe>' +
      '<div class="chips" style="margin:0;padding:8px var(--side)">' + list.map(function (d) { return '<a href="#brief/' + d + '"' + (d === day ? ' aria-current="page"' : "") + ">" + esc(dayName(d)) + "</a>"; }).join("") + "</div>";
    var frame = view.querySelector("iframe"); frame.ready = false;
    function show() { var b = data["brief-" + day]; if (frame.ready && b && !frame.done) { frame.done = true; frame.contentWindow.postMessage(b.html, "*"); } }
    frame.show = show;
  }
  addEventListener("message", function (e) {
    var f = view.querySelector("iframe");
    if (f && e.source === f.contentWindow && e.data === "brief-ready") { f.ready = true; f.show(); }
  });

  // ------------------------------------------------------------ 투자
  var SUBS = [["", "관심종목"], ["index", "지수"], ["macro", "금리·환율·원자재"], ["coin", "코인"], ["news", "뉴스"]];
  function invest(sub) {
    var m = data.market, c = m.config, h = '<div class="chips">' + SUBS.map(function (s) {
      return '<a href="#invest' + (s[0] ? "/" + s[0] : "") + '"' + (s[0] === (sub || "") ? ' aria-current="page"' : "") + ">" + s[1] + "</a>";
    }).join("") + "</div>";
    if (!sub) {
      if (canAct()) h += '<a class="more" style="margin-top:0" href="#add">종목 추가</a>';
      [["kr", "국내"], ["us", "해외"], ["cr", "코인"], ["fx", "채권·원자재"]].forEach(function (g) {
        var w = watchOf(g[0]); if (!w.length) return;
        h += "<h2>" + g[1] + "</h2>" + rows(w.map(function (x) { return [x.symbol, x.name, x.wait]; }), function (x) { return x[2] ? "맥에서 시세를 받으면 보여요" : ""; });
      });
    } else if (sub === "index") {
      h += "<h2>국내</h2>" + rows(c.indices_kr || [], function (x) {
        var b = m.breadth[x[0]]; return b ? "상승 " + fmt(b.up, 0) + " · 하락 " + fmt(b.down, 0) : "";
      }) + "<h2>미국</h2>" + rows(c.indices_us || []) + "<h2>세계</h2>" + rows(c.indices_global || []);
      var f = (c.futures_kr || []).filter(function (x) { return Q(x[0]) && Q(x[0]).p != null; });
      if (f.length) h += "<h2>국내 선물</h2>" + rows(f);
    } else if (sub === "macro") {
      h += "<h2>환율</h2>" + rows(c.fx || []) + "<h2>미국·일본 금리</h2>" + rows((c.rates_us || []).concat(c.rates_other || []));
      if (m.kr_rates.length) h += '<h2>한국 금리</h2><div class="box">' + m.kr_rates.map(function (r) {
        var b = r.bp == null ? null : r.bp;
        return '<div class="row"><span class="nm"><b>' + esc(r.n) + "</b></span>" + line(thinOk(r.sp), 64, 28, b, null, "sp") +
          '<span class="pr num"><b>' + fmt(r.v, 3) + '%</b><span class="' + cls(b) + '">' + (b == null ? "—" : sign(b) + Math.abs(b).toFixed(1) + "bp") + "</span></span></div>";
      }).join("") + "</div>";
      h += "<h2>원자재</h2>" + rows(c.cmdty || [], function (x) { return x[3]; });
    } else if (sub === "coin") {
      var k = m.crypto, side = function (t, l) {
        return (l || []).length ? "<h2>" + t + '</h2><div class="box">' + l.map(function (x) {
          return '<div class="row"><span class="nm"><b>' + esc(x[1]) + "</b><span>" + esc(x[0].replace("KRW-", "")) + '</span></span><span></span><span class="pr num ' + cls(x[2]) + '"><b>' + pct(x[2]) + "</b></span></div>";
        }).join("") + "</div>" : "";
      };
      h += "<h2>업비트<small>상승 " + fmt(k.up, 0) + " · 하락 " + fmt(k.down, 0) + "</small></h2>" + rows(c.crypto || []);
      if ((k.kimchi || []).length) h += '<h2>김치 프리미엄</h2><div class="box">' + k.kimchi.map(function (x) {
        return '<div class="row"><span class="nm"><b>' + esc(x.n) + '</b></span><span></span><span class="pr num ' + cls(x.prem) + '"><b>' + pct(x.prem) + "</b></span></div>";
      }).join("") + "</div>";
      h += side("많이 오른 코인", k.gainers) + side("많이 내린 코인", k.losers);
    } else {
      [["wl", "관심종목"], ["kr", "국내 증시"], ["us", "해외 증시"], ["fx", "금리·환율·원자재"], ["cr", "가상자산"]].forEach(function (g) {
        var l = m.news.filter(function (n) { return n.cat === g[0]; }).sort(function (a, b) { return a.t < b.t ? 1 : -1; }).slice(0, 12);
        if (l.length) h += "<h2>" + g[1] + "</h2>" + newsList(l);
      });
    }
    view.innerHTML = h;
  }
  function thinOk(a) { return (a || []).filter(function (x) { return x != null; }); }

  function range(label, s, lo, hi, p) {
    if (lo == null || hi == null || hi <= lo) return "";
    var at = Math.max(0, Math.min(100, (p - lo) / (hi - lo) * 100));
    return '<div class="range"><span class="meta">' + label + '</span><div class="bar"><i style="left:' + at.toFixed(1) + '%"></i></div><div class="ends num"><span>' + val(s, lo) + "</span><span>" + val(s, hi) + "</span></div></div>";
  }
  function quote(s) {
    var m = data.market, q = Q(s), mo = ((m.morning || {}).rows || []).filter(function (r) { return r.s === s; })[0];
    $("title").textContent = NAME[s] || (mo && mo.n) || s;
    var mk = marketOf(s), star = canAct() && mk ? '<button type="button" class="more" data-star="' + esc(s) + '" data-m="' + mk + '" data-n="' + esc(NAME[s] || s) + '">' + (inWatch(s) ? "관심종목에서 빼기" : "관심종목에 넣기") + "</button>" : "";
    if (!q) { view.innerHTML = '<p class="empty">' + (inWatch(s) ? "맥에서 시세를 받으면 보여요" : "이 종목의 시세가 없어요") + "</p>" + star; return; }
    var h = '<div class="big num"><b>' + price(s) + '</b><span class="' + cls(q.ch) + '">' + move(s) + (YIELD[s] || q.ch == null ? "" : " (" + sign(q.ch) + val(s, Math.abs(q.ch)) + ")") + "</span></div>" +
      '<div class="meta">' + esc(s) + "</div>";
    if ((q.sp || []).length > 1) h += line(q.sp, 360, 168, q.ch, q.sk === "d" ? null : q.pc, "chart") + '<div class="meta">' + (q.sk === "d" ? "최근 " + q.sp.length + "일 종가" : "하루 흐름 · 점선은 전일 종가") + "</div>";
    var r = range("하루 저가 – 고가", s, q.lo, q.hi, q.p) + range("52주 저가 – 고가", s, q.l52, q.h52, q.p);
    if (r) h += '<h2>가격 위치</h2><div class="box">' + r + "</div>";
    var sig = (m.signals || {})[s];
    if (sig) h += '<h2>매매 신호</h2><div class="box"><div class="check">' + esc(sig.join(" · ")) + "</div></div>";
    if (mo && (mo.flow || mo.notes.length)) h += '<h2>점검</h2><div class="box">' + (mo.flow ? '<div class="check">' + esc(mo.flow) + "</div>" : "") + mo.notes.map(function (n) {
      var t = (n.k === "disc" ? "공시: " : "") + n.t;
      return n.k === "video" && n.id ? '<a class="check" href="#item/' + esc(n.id) + '">' + esc(t) + '<br><span class="meta">' + esc(n.from) + " 요약 보기</span></a>" : '<div class="check">' + esc(t) + "</div>";
    }).join("") + "</div>";
    var l = m.news.filter(function (n) { return n.sym === s; }).slice(0, 15);
    if (l.length) h += "<h2>관련 뉴스</h2>" + newsList(l);
    view.innerHTML = h + star;
  }

  // ------------------------------------------------------------ 뉴스
  function news(day) {
    var n = (day && data["news-" + day]) || data.news, dates = data.news.dates, i = dates.indexOf(n.date);
    var step = function (d, label, path) {
      var svg = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + path + '"/></svg>';
      return d ? '<a href="#news/' + d + '" aria-label="' + label + '">' + svg + "</a>" : '<span class="off">' + svg + "</span>";
    };
    var arts = function (l, big) {
      return '<div class="box">' + l.map(function (a, k) {
        return '<div class="line' + (big && !k ? " first" : "") + '"><a class="art"' + out(a.url) + "><b>" + esc(a.title) + '</b><span class="meta">' + esc([a.source, ago(a.t)].filter(Boolean).join(" · ")) + "</span></a>" + ideaBtn(newsSrc(a, a.source)) + "</div>" +
          (a.related.length ? '<details class="rel"><summary>다른 매체 ' + a.related.length + "건</summary>" + a.related.map(function (r) {
            return "<a" + out(r.url) + ">" + esc(r.title) + ' <span class="meta">' + esc(r.source) + "</span></a>";
          }).join("") + "</details>" : "");
      }).join("") + "</div>";
    };
    var search = '<div class="find topic"><input id="news-q" maxlength="80" type="search" aria-label="뉴스 주제" placeholder="지난 호까지 주제 검색" value="' +
      esc(ui.typed) + '"><button type="button" id="news-go">검색</button></div>';
    var put = function (html) {  // 치는 중이면 검색창은 그대로 두고 아래만
      var q = $("news-q");
      if (q && q === document.activeElement) $("news-body").innerHTML = html; else view.innerHTML = search + '<div id="news-body">' + html + "</div>";
    };
    if (ui.topic) {
      put('<button type="button" class="more" id="news-close">지면으로 돌아가기</button>' +
        '<div id="news-results" role="status">지난 호를 검색하고 있어요…</div>');
      var target = $("news-results");
      Promise.all(dates.map(function (date) {
        if (date === data.news.date) return data.news;
        var key = "news-" + date;
        return data[key] || load(key).catch(function () { return null; });
      })).then(function (issues) {
        if (!target.isConnected) return;
        var available = issues.filter(Boolean), groups = window.newsByTopic(available, ui.topic);
        target.innerHTML = '<p class="meta">‘' + esc(ui.topic) + '’ · 기사 ' +
          groups.reduce(function (sum, g) { return sum + g.items.length; }, 0) + '건 · 검색한 신문 ' + available.length + '/' + dates.length + '개 호</p>' +
          (groups.length ? groups.map(function (g) {
            return '<h2>' + esc(dayName(g.date)) + '</h2>' + arts(g.items.map(function (a) {
              return Object.assign({}, a, {related: []});
            }));
          }).join("") : '<p class="empty">다른 주제나 매체명으로 찾아보세요.</p>');
      });
      return;
    }
    var h = '<div class="paper">' + step(dates[i - 1], "지난 호", "M15 5l-7 7 7 7") + "<div><b>" + esc(dayName(n.date)) + '</b><br><span class="meta">제' + esc(n.no) + "호 · " + esc(hm(n.built_at)) + " 발행</span></div>" + step(dates[i + 1], "다음 호", "M9 5l7 7-7 7") + "</div>";
    h += '<div class="chips">' + [["front", "1면"]].concat(n.sections.map(function (s) { return [s.key, s.name]; }), n.trends.length ? [["trend", "뜨는 검색어"]] : [])
      .map(function (s) { return '<button type="button" data-jump="s-' + esc(s[0]) + '">' + esc(s[1]) + "</button>"; }).join("") + "</div>";
    h += '<h2 id="s-front">1면</h2>' + arts(n.front, true);
    n.sections.forEach(function (s) { if (s.items.length) h += '<h2 id="s-' + esc(s.key) + '">' + esc(s.name) + "</h2>" + arts(s.items); });
    if (n.trends.length) h += '<h2 id="s-trend">뜨는 검색어<small>Google 트렌드</small></h2><div class="box">' + n.trends.map(function (t) {
      return '<details><summary><b>' + esc(t.term) + '</b><span class="stat meta">' + esc(t.traffic) + "</span></summary>" + t.news.map(function (a) {
        return '<a class="art"' + out(a.url) + ">" + esc(a.title) + ' <span class="meta">' + esc(a.source) + "</span></a>";
      }).join("") + "</details>";
    }).join("") + "</div>";
    put(h);
  }

  // ------------------------------------------------------------ 요약
  function matches() {
    var q = ui.q.trim().toLowerCase();
    return data.feed.items.filter(function (v) {
      if (ui.filter === "new" && isSeen(v)) return false;
      if (ui.filter === "like" && !isLiked(v)) return false;
      if (ui.ch && v.channel !== ui.ch) return false;
      return !q || [v.title, v.channel, v.one_liner].concat(v.tags || []).join(" ").toLowerCase().indexOf(q) >= 0;
    });
  }
  function posts() {
    var l = matches();
    return (l.length ? l.slice(0, ui.shown).map(function (v) {
      return '<a class="post" href="#item/' + esc(v.id) + '"><span class="meta">' + esc([v.channel, v.kind === "blog" ? "블로그" : "유튜브", ago(v.published)].join(" · ")) + (isLiked(v) ? " · ♥" : "") + "</span><b>" + esc(v.title) + "</b><p>" + esc(v.one_liner) + "</p></a>";
    }).join("") : '<p class="empty">' + (ui.filter === "new" && !ui.q && !ui.ch ? "새 글을 모두 봤어요" : "맞는 글이 없어요") + "</p>") +
      (l.length > ui.shown ? '<button class="more" type="button" id="more">' + (l.length - ui.shown) + "개 더 있어요</button>" : "");
  }
  function feed() {
    var f = document.activeElement;
    if (f && (f.id === "q" || f.id === "ch") && $("posts")) { $("posts").innerHTML = posts(); return; }  // 치는 중이면 목록만
    var ch = {}, n = { "new": 0, like: 0, all: data.feed.items.length };
    data.feed.items.forEach(function (v) { ch[v.channel] = 1; if (!isSeen(v)) n["new"]++; if (isLiked(v)) n.like++; });
    view.innerHTML = '<div class="chips">' + [["new", "새 글"], ["like", "좋아요"], ["all", "전체"]].map(function (f) {
      return '<button type="button" data-filter="' + f[0] + '" aria-pressed="' + (ui.filter === f[0]) + '">' + f[1] + " " + n[f[0]] + "</button>";
    }).join("") + '</div><div class="find"><input id="q" type="search" placeholder="제목·종목·키워드" aria-label="요약 검색" value="' + esc(ui.q) + '"><select id="ch" aria-label="채널"><option value="">모든 채널</option>' +
      Object.keys(ch).sort().map(function (c) { return "<option" + (c === ui.ch ? " selected" : "") + ">" + esc(c) + "</option>"; }).join("") + '</select></div><div id="posts">' + posts() + "</div>";
  }
  function item(id) {
    var v = data.feed.items.filter(function (x) { return x.id === id; })[0];
    if (!v) { view.innerHTML = '<p class="empty">요약을 찾지 못했어요</p>'; return; }
    $("title").textContent = v.channel;
    // 본문은 맥의 build.py가 글자를 모두 이스케이프해 만든 HTML이고, 페이지 보안 규칙(CSP)이 스크립트를 한 번 더 막는다
    var body = v.html != null ? v.html : '<p class="empty">본문을 불러오는 중…</p>';
    view.innerHTML = '<article class="read"><span class="meta">' + esc([v.kind === "blog" ? "블로그" : "유튜브", when(v.published, true)].join(" · ")) + '</span><h2 class="t">' + esc(v.title) + '</h2><div class="body">' + body + "</div>" +
      '<a class="more"' + out(v.url) + ">" + (v.kind === "blog" ? "블로그 원문 보기" : "유튜브에서 보기") + "</a></article>";
    if (canAct()) view.querySelector(".read").insertAdjacentHTML("beforeend", '<div class="acts"><button type="button" class="more" data-mark="seen" aria-pressed="' + isSeen(v) + '">봤어요</button><button type="button" class="more" data-mark="like" aria-pressed="' + isLiked(v) + '">좋아요</button></div>' +
      ideaBtn({ source_type: "video", source_id: v.id, source_title: v.channel + " · " + v.title, source_url: v.url }, "아이디어로 담기"));
    if (v.html == null) (data.bodies ? Promise.resolve() : load("bodies")).then(function () { v.html = data.bodies[id] || '<p class="empty">본문이 없어요</p>'; if (route === "item/" + id) item(id); })
      .catch(function (e) { if (route === "item/" + id) view.querySelector(".body").innerHTML = '<p class="empty">' + esc(e.kind ? e.message : "인터넷에 연결되면 본문을 볼 수 있어요") + "</p>"; });
  }

  // ------------------------------------------------------------ 아이디어
  function ideas() {
    var today = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
    var due = function (n) { return n.remind_on && n.remind_on <= today; };
    var reminder = function (n) {
      if (!n.remind_on || n.status === "done") return "";
      return '<div class="meta remind">' + (due(n) ? "다시 볼 때예요" : "다시 볼 날") + " · " + esc(n.remind_on) + "</div>";
    };
    var card = function (n) {
      var src = n.source_title ? (n.source_type === "video" && n.source_id ? '<a href="#item/' + esc(n.source_id) + '">' : n.source_url ? "<a" + out(n.source_url) + ">" : "<a>") + esc(n.source_title) + "</a>" : "";
      return '<div class="idea' + (n.status === "done" ? " done" : "") + '">' + reminder(n) + '<p>' + esc(n.text) + "</p>" + (n.quote ? "<q>" + esc(n.quote) + "</q>" : "") + src + '<div class="meta">' + esc(when(n.created_at)) + "</div></div>";
    };
    var wait = outbox.filter(function (a) { return a.op === "note"; }).reverse().map(function (a) {
      return '<div class="idea">' + reminder(a) + '<p>' + esc(a.text) + "</p>" + (a.quote ? "<q>" + esc(a.quote) + "</q>" : "") + (a.source_title ? '<span class="meta">' + esc(a.source_title) + "</span>" : "") + '<div class="meta">' + (a.sent ? "보냈어요. 맥이 켜지면 반영돼요" : "인터넷이 되면 보내요") + "</div></div>";
    });
    var open = data.notes.items.filter(function (n) { return n.status !== "done"; }), done = data.notes.items.filter(function (n) { return n.status === "done"; });
    open.sort(function (a, b) { return Number(!!due(b)) - Number(!!due(a)); });
    view.innerHTML = ideaBtn({ source_type: "free" }, "새 아이디어 적기") + "<h2>진행 중<small>" + (open.length + wait.length) + "</small></h2>" + (wait.concat(open.map(card)).join("") || '<p class="empty">적어 둔 아이디어가 없어요</p>') +
      (done.length ? "<h2>완료<small>" + done.length + "</small></h2>" + done.map(card).join("") : "");
  }

  // ------------------------------------------------------------ 할 일 (맥 플래너의 주간 할 일. 날짜는 글자 그대로 "2026-12-28")
  var DOW = "월화수목금토일";
  function kst() { return new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10); }
  function plus(s, n) { var d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
  function monday(s) { return plus(s, -((new Date(s + "T00:00:00Z").getUTCDay() + 6) % 7)); }
  function md(s) { return +s.slice(5, 7) + "/" + +s.slice(8); }
  function weekName(m) { var t = plus(m, 3); return +t.slice(5, 7) + "월 " + Math.ceil(+t.slice(8) / 7) + "주"; }
  function todos() {
    var l = data.todo.items.map(function (t) { return Object.assign({}, t); });
    outbox.forEach(function (a) {
      if (a.op === "todo-add" && !l.some(function (t) { return t.id === a.todo; })) l.push({ id: a.todo, text: a.text, due: a.due, week: a.week, order: +a.id.slice(0, 13), wait: a.sent ? "맥이 켜지면 반영돼요" : "인터넷이 되면 보내요" });
    });
    l.forEach(function (t) { var a = waiting("t:" + t.id); if (a) t.done = a.on; });
    return l.sort(function (a, b) { return (a.order || 0) - (b.order || 0); });
  }
  function todo() {
    var now = monday(kst()), all = todos(), t = kst();
    if (ui.now !== now) { if (!ui.week || ui.week === ui.now) ui.week = now; ui.now = now; }  // 월요일이 되면 새 주로
    var m = ui.week, end = plus(m, 6), of = function (w) { return all.filter(function (x) { return x.due ? x.due >= w && x.due <= plus(w, 6) : x.week === w; }); };
    var items = of(m), left = m === now ? of(plus(m, -7)).filter(function (x) { return !x.done; }) : [];
    var row = function (x) {
      return '<button type="button" class="todo" data-todo="' + esc(x.id) + '" aria-pressed="' + !!x.done + '"' + (canAct() ? "" : " disabled") + '><i><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></i><span>' + esc(x.text) +
        (x.wait ? '<span class="meta">' + x.wait + "</span>" : "") + "</span></button>";
    };
    var step = function (n, label, path, off) {
      return '<button type="button" data-week="' + n + '" aria-label="' + label + '"' + (off ? " disabled" : "") + '><svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + path + '"/></svg></button>';
    };
    var head = '<div class="paper">' + step(-7, "이전 주", "M15 5l-7 7 7 7", m <= data.todo.since) + "<div><b>" + weekName(m) + '</b><br><span class="meta">' + md(m) + " – " + md(end) + " · " +
      items.filter(function (x) { return x.done; }).length + "/" + items.length + " 완료</span></div>" + step(7, "다음 주", "M9 5l7 7-7 7", m >= plus(now, 56)) + "</div>";
    var days = [""].concat([0, 1, 2, 3, 4, 5, 6].map(function (i) { return plus(m, i); })), name = function (d, i) { return d ? md(d) + "(" + DOW[i - 1] + ")" : "이번 주 안에"; };
    var body = days.map(function (d, i) {
      var l = items.filter(function (x) { return (x.due || "") === d; });
      if (!l.length && d !== t) return "";
      return "<h2>" + name(d, i) + (d === t ? "<small>오늘</small>" : "") + '</h2><div class="box">' + (l.map(row).join("") || '<p class="none">오늘 할 일이 없어요</p>') + "</div>";
    }).join("") + (left.length ? "<h2>지난주에 남은 일<small>" + left.length + '</small></h2><div class="box">' + left.map(row).join("") + "</div>" : "");
    if (!body) body = '<p class="empty">이 주에 적어 둔 할 일이 없어요</p>';
    var f = document.activeElement;
    if (f && (f.id === "todo-q" || f.id === "todo-day") && $("todo-body")) { $("todo-head").innerHTML = head; $("todo-body").innerHTML = body; return; }  // 치는 중이면 입력칸은 그대로
    if (days.indexOf(ui.day) < 0 || ui.dayWeek !== m) { ui.day = m === now ? t : ""; ui.dayWeek = m; }
    view.innerHTML = '<div id="todo-head">' + head + "</div>" + (canAct() ? '<div class="find todos"><input id="todo-q" maxlength="120" enterkeyhint="done" aria-label="할 일" placeholder="할 일 추가" value="' + esc(ui.todo) + '"><select id="todo-day" aria-label="날짜">' +
      days.map(function (d, i) { return '<option value="' + d + '"' + (d === ui.day ? " selected" : "") + ">" + name(d, i) + "</option>"; }).join("") + '</select><button type="button" id="todo-go">추가</button></div>' : "") + '<div id="todo-body">' + body + "</div>";
  }
  function addTodo() {
    var q = $("todo-q"), text = q.value.trim(), d = $("todo-day").value; q.focus(); if (!text) return;
    q.value = ui.todo = "";
    var id = "t_p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    act({ op: "todo-add", todo: id, text: text, due: d, week: d ? "" : ui.week }, "할 일을 추가했어요");
  }

  // ------------------------------------------------------------ 종목 추가
  var MK = { kr: "국내", us: "해외", cr: "코인" };
  function hits() {
    var q = ui.find.trim().toLowerCase(); if (!q) return "";
    var l = [];
    data.names.items.forEach(function (x) {  // [이름, 코드, 시장, 영문 이름]
      var n = x[0].toLowerCase(), s = x[1].toLowerCase().replace(/^krw-/, ""), at = n === q || s === q || s.split(".")[0] === q ? 0 : n.indexOf(q) === 0 ? 1 : s.indexOf(q) === 0 ? 2 : n.indexOf(q) > 0 ? 3 : (x[3] || "").toLowerCase().indexOf(q) === 0 ? 4 : -1;
      if (at >= 0) l.push([at, x[0].length, x]);
    });
    l.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    return l.length ? '<div class="box">' + l.slice(0, 40).map(function (h) {
      var x = h[2], on = inWatch(x[1]);
      return '<div class="pickrow"><span class="nm"><b>' + esc(x[0]) + '</b><span class="meta">' + esc(x[1].replace("KRW-", "") + " · " + MK[x[2]]) + '</span></span><button type="button" data-star="' + esc(x[1]) + '" data-m="' + esc(x[2]) + '" data-n="' + esc(x[0]) + '" aria-pressed="' + !!on + '">' + (on ? "빼기" : "넣기") + "</button></div>";
    }).join("") + "</div>" : '<p class="empty">맞는 종목이 없어요</p>';
  }
  function add() {
    if ($("find")) { $("hits").innerHTML = hits(); return; }
    view.innerHTML = '<div class="find one"><input id="find" type="search" autocomplete="off" placeholder="삼성전자, NVDA, 비트코인" aria-label="종목 이름이나 코드" value="' + esc(ui.find) + '"></div><div id="hits">' + hits() + "</div>";
    $("find").focus();
  }

  // ------------------------------------------------------------ 폰 연결 (열쇠 넣기)
  function plain(html) {
    document.body.classList.add("plain"); $("title").textContent = "데일리 갤러리"; $("stamp").textContent = ""; $("notice").hidden = true; $("back").hidden = true;
    view.innerHTML = html;
  }
  function askKey(msg) {
    route = "key";
    plain('<div class="link"><h2>' + (msg ? "다시 연결해 주세요" : "폰을 연결해 주세요") + "</h2><p>" + esc(msg || "맥에서 QR 코드를 띄우고 폰 카메라로 찍으면 연결돼요. 이미 복사한 주소가 있으면 아래에 붙여 넣으세요.") +
      '</p><label for="k">연결 주소</label><input id="k" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="https://…#k=…"><p class="meta" id="kerr" role="alert"></p><button class="more" type="button" id="kgo">연결하기</button></div>');
  }
  function useKey(text) {
    var m = /(?:^|[#&?]k=)([A-Za-z0-9_-]{43})\s*$/.exec(text.trim());
    if (!m) return Promise.reject(fail("연결 주소가 아니에요. #k= 뒤까지 모두 복사했는지 확인해 주세요.", "key"));
    return setKey(m[1]).then(function () { return load("market"); }).then(function () { localStorage.setItem(LS_KEY, m[1]); }, function (e) {
      if (e.kind === "key") { keys = null; throw e; }
      localStorage.setItem(LS_KEY, m[1]);  // 인터넷 문제면 열쇠는 기억해 두고 다음에 확인한다
    });
  }
  function start() {
    var app = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    var ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
    var given = /^#k=/.test(location.hash) ? location.hash : "";
    if (given) {
      useKey(given).then(function () {
        if (ios && !app) {
          // 아이폰의 홈 화면 앱은 사파리와 저장소가 따로라서, 열쇠가 든 지금 주소 그대로 추가해야 이어진다
          $("manifest").remove();
          plain('<div class="link"><h2>연결됐어요. 이제 홈 화면에 추가하세요</h2><ol><li>사파리 아래쪽(또는 ⋯ 안)의 <b>공유</b> 버튼을 눌러요</li><li><b>홈 화면에 추가</b>를 눌러요</li><li>홈 화면의 데일리갤러리 아이콘으로 열어요</li></ol><p>아이콘으로 열었을 때 연결 주소를 물으면, 아래 버튼으로 복사해서 붙여 넣으세요.</p><button class="more" type="button" id="copy">연결 주소 복사</button><button class="more" type="button" id="skip">추가하지 않고 여기서 보기</button></div>');
        } else enter();
      }).catch(function (e) { askKey(e.message); });
      return;
    }
    var k = localStorage.getItem(LS_KEY);
    if (k) setKey(k).then(go, function () { askKey(); }); else askKey();
  }
  function enter() { history.replaceState(null, "", location.pathname + "#today"); go(); }

  // ------------------------------------------------------------ 화면 바꾸기
  function go() {
    if (!keys) return;
    document.body.classList.remove("plain");
    ui.scroll[route] = scrollY;
    var before = route; route = decodeURIComponent(location.hash.slice(1)) || "today";
    var cut = route.indexOf("/"), page = cut < 0 ? route : route.slice(0, cut), arg = cut < 0 ? "" : route.slice(cut + 1);
    if (page === "news" && arg) {  // 지난 신문은 날짜 목록을 받은 뒤에만
      if (!data.news || data.news.dates.indexOf(arg) < 0) { location.replace("#news"); return; }
      if (arg === data.news.date) arg = "";
    }
    var P = {
      today: ["오늘", ["market"], today, "today"], brief: ["시황", ["briefs"], brief, "today", 1],
      invest: ["투자", ["market"], invest, "invest"], q: ["종목", ["market"], quote, "invest", 1], add: ["종목 추가", ["market", "names"], add, "invest", 1],
      news: ["뉴스 스탠드", arg && page === "news" ? ["news", "news-" + arg] : ["news"], news, "news"],
      feed: ["유튜브·블로그 요약", ["feed"], feed, "feed"], item: ["요약", ["feed"], item, "feed", 1],
      ideas: ["내 아이디어", ["notes"], ideas, "ideas"], todo: ["할 일", ["todo"], todo, "todo"]
    }[page];
    if (!P) { location.replace("#today"); return; }
    document.body.classList.toggle("full", page === "brief");
    $("title").textContent = P[0]; $("back").hidden = !P[4]; $("notice").hidden = true; $("stamp").textContent = "";
    [].forEach.call($("tabs").children, function (a) { if (a.getAttribute("href") === "#" + P[3]) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    want = P[1];
    redraw = function () { if (want.every(function (n) { return data[n]; })) { srcs = []; P[2](arg); } };
    draw = function (first) {
      srcs = [];
      if (!first) { keep(function () { P[2](arg); }); return; }
      P[2](arg); scrollTo(0, before === route ? scrollY : P[4] ? 0 : ui.scroll[route] || 0);
    };
    // 이미 받아 둔 목록에서 여는 상세 화면은 다시 받지 않는다
    if (P[4] && want.every(function (n) { return data[n]; })) { draw(true); status(); if (!data.cfg) loadCfg().then(function () { keep(function () { redraw(); }); }); } else need(true);
  }

  $("back").onclick = function () { if (history.length > 1) history.back(); else location.hash = "#today"; };
  $("reload").onclick = function () { if (keys) need(false); };
  [].forEach.call($("tabs").children, function (a) {
    a.addEventListener("click", function (e) { if (a.getAttribute("href") === "#" + route) { e.preventDefault(); scrollTo({ top: 0, behavior: "smooth" }); } else ui.scroll[a.getAttribute("href").slice(1)] = 0; });
  });
  view.addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    if (b.id === "news-go" || b.id === "news-close") {
      ui.typed = b.id === "news-close" ? "" : $("news-q").value;
      ui.topic = ui.typed.trim();
      $("news-q").blur(); redraw(); return;
    }
    if (b.id === "todo-go") { addTodo(); return; }
    if (b.dataset.week) { if ($("todo-q")) $("todo-q").blur(); if ($("todo-day")) $("todo-day").blur(); ui.week = plus(ui.week, +b.dataset.week); redraw(); return; }
    if (b.dataset.todo) {
      var fin = b.getAttribute("aria-pressed") !== "true";
      act({ op: "todo-done", todo: b.dataset.todo, on: fin, date: kst(), text: b.querySelector("span").firstChild.textContent }, fin ? "완료했어요" : "다시 할 일로 되돌렸어요"); return;
    }
    if (b.dataset.jump) { var t = $(b.dataset.jump); if (t) scrollTo({ top: t.getBoundingClientRect().top + scrollY - $("top").offsetHeight - 4, behavior: "smooth" }); }
    else if (b.dataset.filter) { ui.filter = b.dataset.filter; ui.shown = 30; feed(); }
    else if (b.id === "more") { ui.shown += 30; $("posts").innerHTML = posts(); }
    else if (b.dataset.idea) {
      src = srcs[b.dataset.idea]; $("sh-text").value = ""; $("sh-date").value = ""; $("sh-src").textContent = src.quote || src.source_title || ""; $("sheet").showModal(); $("sh-text").focus();
    } else if (b.dataset.star) toggleWatch(b.dataset.star, b.dataset.n, b.dataset.m);
    else if (b.dataset.mark) {
      var on = b.getAttribute("aria-pressed") !== "true", seen = b.dataset.mark === "seen";
      act({ op: b.dataset.mark, video: route.slice(5), on: on }, seen ? (on ? "봤어요로 옮겼어요" : "새 글로 되돌렸어요") : on ? "좋아요에 담았어요" : "좋아요에서 뺐어요");
    }
    else if (b.id === "skip") enter();
    else if (b.id === "copy") navigator.clipboard.writeText(location.href).then(function () { b.textContent = "복사했어요"; }, function () { b.textContent = "주소창을 눌러 직접 복사해 주세요"; });
    else if (b.id === "kgo") { b.disabled = true; useKey($("k").value).then(enter, function (x) { $("kerr").textContent = x.message; b.disabled = false; }); }
  });
  view.addEventListener("keydown", function (e) {
    if (e.target.id === "news-q" && e.key === "Enter" && !e.isComposing) { e.preventDefault(); $("news-go").click(); }
    if (e.target.id === "todo-q" && e.key === "Enter" && !e.isComposing) { e.preventDefault(); addTodo(); }
  });
  view.addEventListener("input", function (e) {
    if (e.target.id === "find") { ui.find = e.target.value; $("hits").innerHTML = hits(); return; }
    if (e.target.id === "news-q") { ui.typed = e.target.value; return; }
    if (e.target.id === "todo-q") { ui.todo = e.target.value; return; }
    if (e.target.id === "todo-day") { ui.day = e.target.value; return; }
    if (e.target.id === "q") ui.q = e.target.value; else if (e.target.id === "ch") ui.ch = e.target.value; else return;
    ui.shown = 30; $("posts").innerHTML = posts();
  });
  addEventListener("hashchange", function () { if (/^#k=/.test(location.hash)) start(); else go(); });
  // 앱을 다시 열거나 켜 둔 채 5분이 지나면 새 자료를 확인한다
  var last = Date.now();
  function wake() { if (document.hidden || !keys || route === "key" || document.body.classList.contains("plain")) return; last = Date.now(); need(false); }
  addEventListener("online", function () { flush(); });
  document.addEventListener("visibilitychange", function () { if (Date.now() - last > 30000) wake(); });
  setInterval(function () { if (Date.now() - last > 300000) wake(); }, 30000);
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(function () {});
  if (!window.crypto || !crypto.subtle || !window.DecompressionStream) plain('<p class="empty">이 브라우저에서는 열 수 없어요. 아이폰은 iOS 16.4 이상, 안드로이드는 최신 크롬이 필요해요.</p>');
  else start();
})();
