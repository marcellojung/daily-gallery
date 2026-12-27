/* 뉴스 스탠드 탭(#news, #news/YYYY-MM-DD): 하루 한 번 만드는 신문
 * 호: data/newsstand/YYYY-MM-DD.js (window.__newsstand(호)), 목록: data/newsstand-index.js (window.NEWSSTAND_INDEX)
 * 만들기: scripts/newsstand.py — 앱이 열려 있으면 {action: "admin", payload: {op: "newsstand"}}로 오늘 호가 없을 때 만든다.
 *         맥 launchd(30분마다 깨는 update.py)도 발행 시각이 지나면 만든다.
 * 출처: Google 뉴스(한국) 주요 뉴스·섹션, Google 트렌드 '지금 뜨는 검색어'(쓰레드·X 인기글 대신, 무료 공식 API가 없어서)
 */
(function () {
  "use strict";
  var native = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.gallery);
  var ED = {}, want = null, building = false, buildMsg = "", tried = {}, reqN = 900000, pend = {};
  var WD = ["일", "월", "화", "수", "목", "금", "토"];
  var FORMAT = 4;  // scripts/newsstand.py의 FORMAT과 같게. 오늘 호가 예전 형식이면 다시 만든다

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function $(id) { return document.getElementById(id); }
  function idx() { return window.NEWSSTAND_INDEX || { dates: [], latest: null, times: ["06:00"] }; }
  var showCrit = false;
  function onTab() { return location.hash.indexOf("#news") === 0; }

  // 관리 탭과 같은 다리(onAdminData)를 쓰되, 요청 번호 900000부터는 이 탭 몫
  var prevAdmin = window.onAdminData;
  window.onAdminData = function (req, res) {
    if (req >= 900000) { var cb = pend[req]; delete pend[req]; if (cb) cb(res || { ok: false }); return; }
    if (prevAdmin) prevAdmin(req, res);
  };
  function call(payload, cb) {
    var r = ++reqN; pend[r] = cb;
    window.webkit.messageHandlers.gallery.postMessage({ action: "admin", req: r, payload: payload });
    setTimeout(function () { if (pend[r]) { delete pend[r]; cb({ ok: false, error: "앱이 답하지 않아요" }); } }, 120000);
  }

  function load(src, cb) {
    var s = document.createElement("script");
    s.src = src + (src.indexOf("?") < 0 ? "?" : "&") + "t=" + Date.now();
    s.onload = function () { s.remove(); cb(true); };
    s.onerror = function () { s.remove(); cb(false); };
    document.head.appendChild(s);
  }
  window.__newsstand = function (ed) { if (ed && ed.date) ED[ed.date] = ed; };
  function loadEd(date, cb) {
    if (ED[date]) { cb(ED[date]); return; }
    load("data/newsstand/" + date + ".js", function () { cb(ED[date] || null); });
  }

  // 지금 보여 줄 호의 날짜 (첫 발행 시각 전이면 어제), 가장 최근에 지난 발행 시각
  function kstNow() { var now = new Date(); return new Date(now.getTime() + (now.getTimezoneOffset() + 540) * 60000); }
  function ymd(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
  function times() { return (idx().times || ["06:00"]).slice().sort(); }
  function editionDay() {
    var k = kstNow(), hm = String(k.getHours()).padStart(2, "0") + ":" + String(k.getMinutes()).padStart(2, "0");
    return ymd(hm < times()[0] ? new Date(k.getTime() - 86400000) : k);
  }
  function lastSlot() {  // "YYYY-MM-DDTHH:MM" (한국시간)
    var k = kstNow(), hm = String(k.getHours()).padStart(2, "0") + ":" + String(k.getMinutes()).padStart(2, "0");
    var ts = times(), past = ts.filter(function (t) { return t <= hm; });
    return past.length ? ymd(k) + "T" + past[past.length - 1] : ymd(new Date(k.getTime() - 86400000)) + "T" + ts[ts.length - 1];
  }
  function stale(ed) { return !ed || (ed.v || 1) < FORMAT || String(ed.built_at || "").slice(0, 16) < lastSlot(); }
  function longDate(d) {
    var p = d.split("-"), dt = new Date(+p[0], +p[1] - 1, +p[2]);
    return +p[0] + "년 " + +p[1] + "월 " + +p[2] + "일 " + WD[dt.getDay()] + "요일";
  }
  function hm(t, day) {
    if (!t) return "";
    return t.slice(0, 10) === day ? t.slice(11, 16) : (+t.slice(5, 7)) + "." + (+t.slice(8, 10)) + " " + t.slice(11, 16);
  }
  // 외국어 기사·화제는 한국어로 옮겨 보여 주고 원문은 작게(마우스를 올리면 전체)
  function link(x, cls) { return '<a class="' + (cls || "") + '" href="' + esc(x.url) + '" target="_blank" rel="noopener"' + (x.title_orig ? ' title="원문: ' + esc(x.title_orig) + '"' : "") + ">" + esc(x.title) + "</a>" + (x.title_orig ? ' <span class="ns-tr">번역</span>' : ""); }
  function term(x) { return esc(x.term) + (x.term_orig ? ' <span class="ns-orig" title="원문 검색어">' + esc(x.term_orig) + "</span>" : ""); }
  function meta(x, day) { return '<span class="ns-meta">' + esc(x.source || "") + (x.t ? " · " + esc(hm(x.t, day)) : "") + "</span>"; }
  function img(src, cls) { return src ? '<img class="' + cls + '" src="' + esc(src) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">' : ""; }
  function related(x, n) {
    var r = (x.related || []).slice(0, n);
    return r.length ? '<ul class="ns-rel">' + r.map(function (y) { return "<li>" + link(y) + ' <span class="ns-meta">' + esc(y.source) + "</span></li>"; }).join("") + "</ul>" : "";
  }

  // ---------------------------------------------------------------- 지면
  function masthead(ed, day) {
    var d = idx().dates || [], i = d.indexOf(day);
    var prev = i > 0 ? d[i - 1] : i < 0 && d.length ? d[d.length - 1] : null, next = i >= 0 && i < d.length - 1 ? d[i + 1] : null;
    var opts = d.slice().reverse().map(function (x) { return '<option value="' + x + '"' + (x === day ? " selected" : "") + ">" + esc(x.replace(/-/g, ".")) + "</option>"; }).join("");
    var secs = ed ? [["ns-front", "1면"], ["ns-buzz", "오늘의 화제"]].concat((ed.sections || []).filter(function (s) { return s.items.length; }).map(function (s) { return ["ns-s-" + s.key, s.name]; })) : [];
    return '<div class="ns-top"><span>' + esc(longDate(day)) + (ed ? " · 제" + ed.no + "호" + (ed.pan > 1 ? " " + ed.pan + "판" : "") : "") + "</span>" +
      '<span class="ns-sp"></span>' + (ed ? '<span class="ns-meta">' + esc(ed.built_at.slice(11, 16)) + " 발행 · 발행 시각 " + esc(times().join(", ")) + "</span>" : "") +
      '<button class="ns-btn ghost" data-ns-crit="1">선정 기준</button>' +
      (native ? '<button class="ns-btn" data-ns-rebuild="1"' + (building ? " disabled" : "") + ' title="오늘 신문을 지금 새로 찍어요">↻ 오늘 호 다시 만들기</button>' : "") +
      '<span class="ns-nav"><button data-ns-go="' + (prev || "") + '"' + (prev ? "" : " disabled") + ' title="이전 호 (←)">‹</button>' +
      (d.length ? '<select id="ns-pick" title="지난 호">' + (i < 0 ? '<option selected>' + esc(day.replace(/-/g, ".")) + "</option>" : "") + opts + "</select>" : "") +
      '<button data-ns-go="' + (next || "") + '"' + (next ? "" : " disabled") + ' title="다음 호 (→)">›</button></span></div>' +
      (showCrit ? criteria() : "") +
      '<div class="ns-mast"><h1>데일리 스탠드</h1><p>AI · 경제 · 화제 · SNS를 한 장에</p></div>' +
      (secs.length ? '<div class="ns-index">' + secs.map(function (s) { return '<a href="#" data-ns-jump="' + s[0] + '">' + esc(s[1]) + "</a>"; }).join("") + "</div>" : "");
  }
  function criteria() {
    return '<div class="ns-crit"><b>기사는 이렇게 골라요</b><ul>' +
      "<li><b>면</b> — 최근 24시간 Google 뉴스(한국)에서. 경제·테크는 Google 뉴스 섹션, AI·증시·투자·세계 경제·SNS 화제는 주제 낱말 검색(예: AI = 인공지능·생성형·챗GPT·오픈AI…, SNS 화제 = 누리꾼·SNS·커뮤니티·밈·스레드·틱톡…). 순서는 Google 뉴스가 매긴 순서(관련도·최신), 면마다 9개까지.</li>" +
      "<li><b>1면</b> — SNS 화제를 뺀 다섯 면 기사 가운데 <b>같은 소식을 다룬 다른 매체 기사가 많은 것</b>(Google 뉴스가 묶어 준 기사 수)부터, 같으면 각 면에서 앞 순서. AI 면 1위 기사는 늘 1면 위쪽(5위 안).</li>" +
      "<li><b>오늘의 화제</b> — Google 트렌드 한국 '지금 뜨는 검색어' 순위(검색량), 검색어마다 관련 기사·사진.</li>" +
      "<li><b>빼는 것</b> — 제목(화제는 검색어나 관련 기사 절반 이상)에 정치 낱말(국회·대통령·정당·선거·탄핵·장관·정치인 이름 등)이 있으면 싣지 않아요. 면끼리 겹치는 기사는 한 번만.</li>" +
      "<li><b>언제</b> — 관리 탭 '발행 시각'마다(지금 " + esc(times().join(", ")) + "). 같은 날 다시 찍으면 2판·3판.</li></ul></div>";
  }
  function frontPage(ed, day) {
    var f = ed.front || [];
    if (!f.length) return "";
    var lead = f[0], subs = f.slice(1, 5), rest = f.slice(5, 17);
    var sec = function (x) { return x.sec ? '<div class="ns-kicker">' + esc(x.sec) + "</div>" : ""; };
    var left = '<article class="ns-lead"><div class="ns-kicker">1면 머리기사' + (lead.sec ? " · " + esc(lead.sec) : "") + "</div><h2>" + link(lead) + "</h2>" + meta(lead, day) + related(lead, 3) + "</article>" +
      (subs.length ? '<div class="ns-subs">' + subs.map(function (x) { return "<article>" + sec(x) + "<h3>" + link(x) + "</h3>" + meta(x, day) + related(x, 1) + "</article>"; }).join("") + "</div>" : "") +
      (rest.length ? '<div class="ns-kicker">주요 뉴스</div><ul class="ns-list ns-cols">' + rest.map(function (x) { return "<li>" + link(x) + " " + meta(x, day) + "</li>"; }).join("") + "</ul>" : "");
    return '<section class="ns-front" id="ns-front"><div class="ns-main">' + left + '</div><aside class="ns-side">' + buzzSide(ed, day) + "</aside></section>";
  }
  function traffic(t) { return t ? esc(t.replace(/\+$/, "")) + "+ 검색" : ""; }
  function buzzSide(ed, day) {
    var tr = (ed.trends || []).slice(0, 10);
    if (!tr.length) return '<div class="ns-kicker">오늘의 화제</div><p class="ns-empty">화제 검색어를 받지 못했어요.</p>';
    var top = tr[0], pic = top.picture || ((top.news[0] || {}).picture);
    return '<div class="ns-kicker">오늘의 화제 <small>지금 뜨는 검색어</small></div>' +
      '<div class="ns-buzz-top">' + img(pic, "ns-pic") + '<div class="ns-term">1. ' + term(top) + "</div>" + '<span class="ns-meta">' + traffic(top.traffic) + "</span>" +
      (top.news[0] ? '<div class="ns-buzz-news">' + link(top.news[0]) + ' <span class="ns-meta">' + esc(top.news[0].source) + "</span></div>" : "") + "</div>" +
      '<ol class="ns-rank" start="2">' + tr.slice(1).map(function (x) {
        return "<li><b>" + term(x) + '</b> <span class="ns-meta">' + traffic(x.traffic) + "</span>" + (x.news[0] ? "<div>" + link(x.news[0]) + "</div>" : "") + "</li>";
      }).join("") + "</ol>" + '<a href="#" class="ns-more" data-ns-jump="ns-buzz">화제 깊이 보기 ›</a>';
  }
  function sectionsBlock(ed, day) {
    var ss = (ed.sections || []).filter(function (s) { return s.items.length; });
    if (!ss.length) return "";
    return '<div class="ns-secs">' + ss.map(function (s) {
      var a = s.items[0], rest = s.items.slice(1, 8);
      return '<section class="ns-sec" id="ns-s-' + esc(s.key) + '"><h2 class="ns-h">' + esc(s.name) + "</h2>" +
        '<article class="ns-sec-lead"><h3>' + link(a) + "</h3>" + meta(a, day) + related(a, 1) + "</article>" +
        '<ul class="ns-list">' + rest.map(function (x) { return "<li>" + link(x) + " " + meta(x, day) + "</li>"; }).join("") + "</ul></section>";
    }).join("") + "</div>";
  }
  function buzzBlock(ed) {
    var tr = (ed.trends || []).filter(function (x) { return x.news && x.news.length; });
    if (!tr.length) return "";
    return '<section class="ns-buzz" id="ns-buzz"><h2 class="ns-h">오늘의 화제 · 깊이 보기 <small>사람들이 지금 많이 찾는 것과 그 기사</small></h2><div class="ns-cards">' +
      tr.map(function (x, i) {
        var pic = x.picture || (x.news[0] || {}).picture;
        return '<article class="ns-card">' + img(pic, "ns-cpic") + '<div class="ns-cbody"><div class="ns-term"><span class="ns-no">' + ((ed.trends || []).indexOf(x) + 1) + "</span>" + term(x) +
          '</div><span class="ns-meta">' + traffic(x.traffic) + "</span><ul>" + x.news.slice(0, 3).map(function (n) { return "<li>" + link(n) + ' <span class="ns-meta">' + esc(n.source) + "</span></li>"; }).join("") + "</ul></div></article>";
      }).join("") + "</div></section>";
  }
  function footer(ed) {
    return '<footer class="ns-foot"><span>출처 · ' + esc(ed.sources.news) + " · " + esc(ed.sources.trends) + "</span>" +
      '<span>정치 기사는 싣지 않아요. 쓰레드·X 인기글은 무료 공식 API가 없어 Google 트렌드 화제 검색어와 SNS 화제 기사로 대신해요.</span>' +
      (ed.errors && ed.errors.length ? '<span class="ns-err">못 받은 면 · ' + esc(ed.errors.join(" · ")) + "</span>" : "") +
      "</footer>";
  }

  var topic = "", searchId = 0;
  function searchBar() {
    return '<form class="ns-search" id="ns-search" role="search"><label for="ns-query">주제별 모아보기</label>' +
      '<input type="search" id="ns-query" maxlength="80" placeholder="지난 호까지 검색 · 예: 반도체 수출" value="' + esc(topic) + '">' +
      '<button class="ns-btn" type="submit">검색</button>' +
      (topic ? '<button class="ns-btn ghost" type="button" data-ns-close>지면으로</button>' : "") + '</form>';
  }
  async function showTopic() {
    var id = ++searchId, box = $("ns-results"), dates = (idx().dates || []).filter(function (d) { return /^\d{4}-\d\d-\d\d$/.test(d); }).slice().reverse();
    var editions = [];
    for (var i = 0; i < dates.length; i += 8) {
      if (id !== searchId || !box.isConnected) return;
      var batch = await Promise.all(dates.slice(i, i + 8).map(function (d) {
        return new Promise(function (resolve) { loadEd(d, resolve); });
      }));
      editions = editions.concat(batch.filter(Boolean));
    }
    if (id !== searchId || !box.isConnected) return;
    var groups = window.newsByTopic(editions, topic);
    var total = groups.reduce(function (n, g) { return n + g.items.length; }, 0);
    box.innerHTML = '<p class="ns-kicker">‘' + esc(topic) + '’ · 기사 ' + total + '건 · ' + groups.length + '개 호' +
      (dates.length > editions.length ? " · 불러오지 못한 호 " + (dates.length - editions.length) + "개" : "") + '</p>' +
      (groups.length ? groups.map(function (g) {
        return '<section><h2 class="ns-h"><a href="#news/' + esc(g.date) + '" data-ns-edition>' + esc(longDate(g.date)) + ' <small>지면 보기 ›</small></a></h2><ul class="ns-list">' +
          g.items.map(function (x) { return "<li>" + link(x) + " " + meta(x, g.date) + "</li>"; }).join("") + "</ul></section>";
      }).join("") : '<p class="ns-empty">해당 기사가 없어요. 다른 주제나 매체명으로 찾아보세요.</p>');
  }
  document.addEventListener("submit", function (e) {
    if (e.target.id !== "ns-search") return;
    e.preventDefault(); topic = $("ns-query").value.trim(); paint(); $("ns-query").focus();
  });
  document.addEventListener("search", function (e) {
    if (e.target.id === "ns-query" && !e.target.value && topic) { topic = ""; paint(); $("ns-query").focus(); }
  }, true);

  function paint() {
    var main = $("main"); if (!main || !onTab()) return;
    var day = want || editionDay();
    if (!want && !ED[day] && idx().latest && ED[idx().latest]) day = idx().latest;  // 오늘 호가 아직 없으면 마지막 호
    var ed = ED[day], target = want || editionDay();
    var banner = "";
    if (building) banner = '<div class="ns-banner"><span class="ns-spin"></span>' + esc(target.replace(/-/g, ".")) + " 신문을 만드는 중이에요… 10~20초 걸려요." + (ed && day !== target ? " 그동안 지난 호를 보여 드려요." : "") + "</div>";
    else if (buildMsg) banner = '<div class="ns-banner warn">' + esc(buildMsg) + (native ? ' <button class="ns-btn" data-ns-rebuild="1">다시 시도</button>' : "") + "</div>";
    var body;
    if (ed) body = frontPage(ed, day) + buzzBlock(ed) + sectionsBlock(ed, day) + footer(ed);
    else if (building) body = '<div class="ns-empty big">잠시만요, 오늘 아침 신문을 찍고 있어요.</div>';
    else body = '<div class="ns-empty big">' + esc(day.replace(/-/g, ".")) + " 호가 없어요." +
      (native ? "" : "<br><small>맥 앱에서 열면 만들어요. 터미널: <code>python3 scripts/newsstand.py</code></small>") + "</div>";
    if (topic) body = '<div id="ns-results" role="status">지난 호를 검색하고 있어요…</div>';
    var y = window.scrollY;
    main.innerHTML = '<div id="ns">' + banner + '<div class="ns-paper">' + masthead(topic ? null : ed, day) + searchBar() + body + "</div></div>";
    if (topic) showTopic();
    window.scrollTo(0, y);
  }
  function build(force) {
    if (!native || building) return;
    var day = editionDay();
    building = true; buildMsg = ""; tried[day] = true; paint();
    if (idx().latest && idx().latest !== day) loadEd(idx().latest, function () { paint(); });
    call({ op: "newsstand", force: !!force }, function (res) {
      building = false;
      if (!res.ok) buildMsg = "신문을 만들지 못했어요 · " + (res.error || "");
      delete ED[day];
      load("data/newsstand-index.js", function () { loadEd(want || day, function () { paint(); }); });
    });
  }

  window.renderNewsstand = function (date) {
    topic = "";
    want = /^\d{4}-\d{2}-\d{2}$/.test(date || "") ? date : null;
    var day = want || editionDay();
    load("data/newsstand-index.js", function () {
      var have = (idx().dates || []).indexOf(day) >= 0;
      if (!want && !have && native && !tried[day]) { build(false); return; }
      if (have) loadEd(day, function (ed) {
        if (!want && native && stale(ed) && !tried[day]) { build(false); return; }  // 다음 발행 시각이 지났거나 지면 구성이 바뀌었으면 새로 찍음
        paint();
      });
      else if (!want && idx().latest) loadEd(idx().latest, function () { paint(); });
      else paint();
    });
    paint();
  };

  document.addEventListener("click", function (e) {
    if (!onTab()) return;
    var edition = e.target.closest("[data-ns-edition]");
    if (edition && edition.hash !== location.hash) return;  // 해시를 바꾼 뒤 새 호를 그린다.
    if (edition || e.target.closest("[data-ns-close]")) {
      e.preventDefault(); topic = ""; paint(); window.scrollTo(0, 0); return;
    }
    var g = e.target.closest("[data-ns-go]");
    if (g && !g.disabled) { var d = g.getAttribute("data-ns-go"); if (d) location.hash = "#news/" + d; return; }
    var j = e.target.closest("[data-ns-jump]");
    if (j) { e.preventDefault(); var t = $(j.getAttribute("data-ns-jump")); if (t) window.scrollTo({ top: t.getBoundingClientRect().top + window.scrollY - 80, behavior: "smooth" }); return; }
    if (e.target.closest("[data-ns-crit]")) { showCrit = !showCrit; paint(); return; }
    var rb = e.target.closest("[data-ns-rebuild]");
    if (rb && !rb.disabled) { if (location.hash !== "#news") location.hash = "#news"; tried = {}; want = null; build(true); }
  });
  document.addEventListener("change", function (e) { if (onTab() && e.target.id === "ns-pick") location.hash = "#news/" + e.target.value; });
  document.addEventListener("keydown", function (e) {
    if (!onTab() || e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || "")) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      var b = document.querySelectorAll("#ns [data-ns-go]")[e.key === "ArrowLeft" ? 0 : 1];
      if (b && !b.disabled) { e.preventDefault(); b.click(); }
    }
  });
})();
