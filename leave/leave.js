/* 플래너 탭(육아휴직): 주간 체크 · 할 일 · 주간 인포그래픽
 * 앱(맥)에서는 data/gallery.db(leave_docs 표)에 저장하고 data/leave-data.js로 옮겨 적는다(scripts/db.py leave).
 * 브라우저로 열었을 때는 이 브라우저(localStorage)에만 저장한다.
 * index.html의 route()가 #leave/<check|todo|report>에서 window.renderLeave(sub)를 부른다.
 */
(function () {
  "use strict";
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var pad = function (n) { return String(n).padStart(2, "0"); };
  var ymd = function (d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); };
  var parse = function (s) { var p = String(s).split("-").map(Number); return new Date(p[0], (p[1] || 1) - 1, p[2] || 1); };
  var addDays = function (d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); };
  var monday = function (d) { return addDays(d, -((d.getDay() + 6) % 7)); };
  var today = function () { var n = new Date(); return new Date(n.getFullYear(), n.getMonth(), n.getDate()); };
  var days = function (a, b) { return Math.round((b - a) / 864e5); };
  var md = function (d) { return (d.getMonth() + 1) + "/" + d.getDate(); };
  var mdK = function (d) { return (d.getMonth() + 1) + "월 " + d.getDate() + "일"; };
  var fmt = function (d) { return d.getFullYear() + "." + (d.getMonth() + 1) + "." + d.getDate(); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  var uid = function () { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); };
  var col = function (c) { return /^#[0-9a-f]{6}$/i.test(c) ? c : "#1f5f4a"; };
  var CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  var DOW = ["월", "화", "수", "목", "금", "토", "일"];
  var COLORS = ["#1f5f4a", "#b8664a", "#4f6f8f", "#b08a3e", "#7d6489", "#4f8a84", "#a0566b", "#6e6d67"];
  var DEF_SET = { start: "2026-12-21", daycare: "2027-03-02", back: "2027-03-22" };
  var DEF_GOALS = [
    { id: "g1", name: "수영", target: 2, color: COLORS[0] },
    { id: "g2", name: "독서 20분", target: 5, color: COLORS[1] },
    { id: "g3", name: "자기계발 30분", target: 3, color: COLORS[2] },
    { id: "g4", name: "아기와 나들이", target: 1, color: COLORS[3] },
    { id: "g5", name: "생활 리듬 지키기", target: 7, color: COLORS[4] }];
  var PHASES = [
    { id: "now", name: "아기와 함께", sub: "12월 말 ~ 2월" },
    { id: "daycare", name: "어린이집 적응", sub: "3월 초" },
    { id: "work", name: "복직 준비", sub: "3월" }];
  var DEF_TODOS = [
    ["now", "수영장 시간표 확인하고 등록하기"], ["now", "수영 가는 시간에 아기 볼 사람 정하기"], ["now", "휴직 동안 읽을 책 6권 고르기"], ["now", "자기계발 주제 하나 정하기"], ["now", "아기 사진 월별로 정리하기"],
    ["daycare", "어린이집 입소 서류 확인하기"], ["daycare", "준비물 챙기기 (이름표, 여벌 옷, 기저귀)"], ["daycare", "기상·낮잠·식사 시간 어린이집에 맞추기"], ["daycare", "적응 기간에는 큰 일정 비워 두기"],
    ["work", "등하원 동선과 시간 정하기"], ["work", "아기 아플 때 맡길 사람·소아과 정해 두기"], ["work", "집안일 분담 다시 정하기"], ["work", "복직 1~2주 전 업무 자료 훑어보기"], ["work", "복직일 회사와 확인하기"]
  ].map(function (x, i) { return { _id: "t_d" + (i + 1), text: x[1], phase: x[0], done: false, order: i }; });
  var VIEWS = { check: "주간 체크", todo: "할 일", report: "주간 인포그래픽" };

  // ---------- 저장 ----------
  var native = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.gallery);
  var LS = "dailyGallery.leave";
  var ID_RE = /^(settings|goals|w\d{4}-\d{2}-\d{2}|t_[A-Za-z0-9_]{1,40})$/;
  var S = { settings: {}, goals: null, weeks: {}, todos: {} };
  var docs = {}, unsynced = [], req = 0;
  function apply(id, data) {
    docs[id] = data;
    if (id === "settings") S.settings = data;
    else if (id === "goals") S.goals = data;
    else if (id[0] === "w") S.weeks[id] = data;
    else S.todos[id] = data;
  }
  (function load() {
    var file = window.LEAVE || {}, local = {};
    try { local = JSON.parse(localStorage.getItem(LS) || "{}") || {}; } catch (e) {}
    var ids = {};
    Object.keys(file).concat(Object.keys(local)).forEach(function (k) { ids[k] = 1; });
    Object.keys(ids).forEach(function (id) {
      if (!ID_RE.test(id)) return;
      var f = file[id], l = local[id];
      var pick = !f ? l : !l ? f : ((l._t || 0) > (f._t || 0) ? l : f);
      if (pick && typeof pick === "object") apply(id, pick);
      // 앱 DB에 아직 없는(또는 더 오래된) 것은 앱에 다시 보낸다
      if (native && l && (!f || (l._t || 0) > (f._t || 0))) unsynced.push([id, l]);
    });
  })();
  function saveLocal() { try { localStorage.setItem(LS, JSON.stringify(docs)); } catch (e) {} }
  function post(id, data) {
    if (!native) return;
    try { window.webkit.messageHandlers.gallery.postMessage({ action: "leave", req: ++req, payload: { id: id, data: data } }); } catch (e) {}
  }
  window.onLeaveSaved = function (r, res) { if (!res || !res.ok) toast("앱 DB에 저장하지 못했어요" + (res && res.error ? " · " + esc(res.error) : "")); };
  unsynced.forEach(function (x) { post(x[0], x[1]); });
  function put(id, data, quiet) {
    var d = Object.assign({}, data, { _id: id, _t: Date.now() });
    if (id[0] === "w" && id < "w" + ymd(monday(today())) && !d.goals) d.goals = goals();
    apply(id, d); saveLocal(); post(id, d);
    if (!quiet) refresh(); // 회고 저장(quiet)은 다시 그리지 않는다: 바로 이어진 클릭이 사라지지 않게
  }

  var set = function () { return Object.assign({}, DEF_SET, S.settings); };
  var goals = function (snapshot) {
    var list = snapshot || (S.goals && S.goals.list);
    return (list && list.length ? list : DEF_GOALS).map(function (g) {
      return Object.assign({}, g, { color: col(g.color), target: Math.min(7, Math.max(1, +g.target || 1)) });
    });
  };
  function todos() {
    var m = {}, order = [];
    DEF_TODOS.forEach(function (t) { m[t._id] = t; order.push(t._id); });
    Object.keys(S.todos).forEach(function (k) { if (!m[k]) order.push(k); m[k] = Object.assign({}, m[k], S.todos[k], { _id: k }); });
    return order.map(function (k) { return m[k]; }).filter(function (t) { return !t.deleted && t.text; });
  }
  var W0 = function () { return monday(parse(set().start)); };
  var NW = function () { return Math.max(1, Math.ceil(days(W0(), parse(set().back)) / 7)); };
  var wStart = function (i) { return addDays(W0(), 7 * i); };
  var wId = function (i) { return "w" + ymd(wStart(i)); };
  var week = function (i) { return S.weeks[wId(i)] || { checks: {}, note: "" }; };
  var clampW = function (i) { return Math.min(NW() - 1, Math.max(0, i)); };
  var nowW = function () { return clampW(Math.floor(days(W0(), today()) / 7)); };
  var cur = nowW(), view = "check";
  function cnt(a) { return (a || []).slice(0, 7).reduce(function (s, x) { return s + (x ? 1 : 0); }, 0); }
  function stats(i) {
    var w = week(i);
    var gs = goals(w.goals).map(function (g) { var a = ((w.checks || {})[g.id] || []).slice(0, 7); return Object.assign({}, g, { arr: a, done: cnt(a) }); });
    var tgt = 0, got = 0, checks = 0;
    gs.forEach(function (g) { tgt += g.target; got += Math.min(g.done, g.target); checks += g.done; });
    return { gs: gs, pct: tgt ? got / tgt : 0, checks: checks };
  }
  function phaseNow() { var st = set(), t = today(), d = parse(st.daycare); return t < d ? "now" : days(d, t) < 14 ? "daycare" : "work"; }

  // ---------- 화면 ----------
  function skeleton() {
    var top = '<div class="toolbar lv-top">' +
      Object.keys(VIEWS).map(function (k) { return '<button class="chip' + (k === view ? " on" : "") + '" data-lv-go="' + k + '">' + VIEWS[k] + "</button>"; }).join("") +
      '<span class="lv-range" id="lv-range"></span><button class="chip" id="lv-set">기간 설정</button></div>' +
      '<div class="lv-dd" id="lv-dd"></div><div class="lv-leave" id="lv-leave"></div>';
    var body = "";
    if (view === "check") {
      body = '<div class="lv-week"></div>' +
        '<div class="lv-panel"><div id="lv-grid" class="lv-grid" role="group" aria-label="요일별 목표 체크"></div>' +
        '<div class="lv-racts"><button class="chip" id="lv-edit-goals">목표 편집</button><span class="lv-sample">처음 목표와 할 일은 예시예요. 자유롭게 바꾸세요.</span></div></div>' +
        '<label class="lv-note"><span>이번 주 한 줄 회고</span><textarea id="lv-note" rows="2" maxlength="300" placeholder="이번 주 가장 좋았던 순간, 다음 주에 바꿀 한 가지"></textarea></label>';
    } else if (view === "todo") {
      body = '<div class="lv-wtop" id="lv-wtop"></div><div id="lv-left"></div><div class="lv-wdays" id="lv-wdays"></div>' +
        '<div class="day">기간별 할 일</div><div class="lv-tsum"><b id="lv-tdone">0 / 0</b><span>완료</span><div class="lv-bar"><i id="lv-tbar"></i></div></div>' +
        '<form id="lv-add" class="lv-add"><input id="lv-add-text" placeholder="할 일 추가" maxlength="120" aria-label="할 일" autocomplete="off">' +
        '<select id="lv-add-phase" aria-label="단계">' + PHASES.map(function (p) { return '<option value="' + p.id + '">' + p.name + "</option>"; }).join("") + "</select>" +
        '<input id="lv-add-due" type="date" aria-label="날짜 (선택)"><button class="lv-pri">추가</button></form>' +
        '<div id="lv-cols" class="lv-cols"></div>';
    } else {
      body = '<div class="lv-week"></div><p class="lv-rt" id="lv-rt"></p>' +
        '<div class="lv-hero"><div class="lv-ring" id="lv-ring"></div><div class="lv-figs" id="lv-figs"></div></div>' +
        '<div class="day" id="lv-gtitle">목표별 이번 주</div><div id="lv-gbars" class="lv-panel"></div>' +
        '<div class="day">휴직 전체 흐름</div><div class="lv-panel"><div id="lv-timeline"></div><div id="lv-weeks" class="lv-weeks"></div>' +
        '<p class="lv-legend"><i style="background:var(--accent)"></i>주간 달성률<i style="background:#b8664a"></i>어린이집 다니는 주 · 막대를 누르면 그 주로 이동</p></div>' +
        '<div class="day">지금까지 누적</div><div id="lv-totals" class="lv-totals"></div><div id="lv-quote"></div>';
    }
    $("#main").innerHTML = '<div id="lv" data-view="' + view + '">' + top + body + "</div>";
    if (view === "check") $("#lv-note").addEventListener("input", onNote);
    if (view === "check") $("#lv-note").addEventListener("blur", flushNote);
    if (view === "todo") { $("#lv-add-phase").value = phaseNow(); $("#lv-add").addEventListener("submit", onAdd); $("#lv-wdays").addEventListener("submit", onDayAdd); }
  }

  function refresh() {
    if (!$("#lv")) return;
    head(); weekbars();
    if (view === "check") renderCheck();
    else if (view === "todo") renderTodo();
    else renderReport();
  }
  function head() {
    var st = set(), A = parse(st.start), D = parse(st.daycare), B = parse(st.back), T = today();
    $("#lv-range").textContent = "육아휴직 " + fmt(A) + " – " + fmt(addDays(B, -1));
    var items = [[A, "육아휴직 시작", "육아휴직"], [D, "어린이집 입소", "어린이집"], [B, "복직", "복직"]].map(function (x) {
      var n = days(T, x[0]);
      return { n: n, label: n > 0 ? x[1] : x[2], txt: n > 0 ? "D-" + n : n === 0 ? "D-day" : (1 - n) + "일째", d: x[0] };
    });
    var nx = -1; items.some(function (x, i) { if (x.n >= 0) { nx = i; return true; } return false; });
    $("#lv-dd").innerHTML = items.map(function (x, i) { return '<div class="lv-d' + (i === nx ? " next" : "") + '"><b>' + x.txt + "</b><span>" + x.label + " · " + mdK(x.d) + "</span></div>"; }).join("");
    var tot = Math.max(1, days(A, B)), p = function (d) { return Math.min(100, Math.max(0, days(A, d) / tot * 100)); };
    $("#lv-leave").innerHTML = '<i style="width:' + p(T) + '%"></i><em style="left:' + p(D) + '%"></em>';
  }
  function weekbars() {
    var s = stats(cur), ws = wStart(cur), we = addDays(ws, 6);
    var h = '<button class="lv-ib" data-lv-w="-1" aria-label="이전 주"' + (cur <= 0 ? " disabled" : "") + ">‹</button>" +
      '<p class="lv-wk">' + (cur + 1) + "주차 <span>/ " + NW() + "</span><small>" + mdK(ws) + " – " + mdK(we) + "</small></p>" +
      '<button class="lv-ib" data-lv-w="1" aria-label="다음 주"' + (cur >= NW() - 1 ? " disabled" : "") + ">›</button>" +
      (cur !== nowW() ? '<button class="chip" data-lv-w="0">이번 주</button>' : "") +
      '<span class="lv-pct">' + Math.round(s.pct * 100) + "%</span>";
    $$(".lv-week").forEach(function (e) { e.innerHTML = h; });
  }
  function renderCheck() {
    var s = stats(cur), ws = wStart(cur), t = ymd(today()), T = today();
    var h = '<div class="lv-gh"></div>';
    for (var d = 0; d < 7; d++) { var dt = addDays(ws, d); h += '<div class="lv-dh' + (ymd(dt) === t ? " today" : "") + '">' + DOW[d] + "<small>" + md(dt) + "</small></div>"; }
    h += '<div class="lv-dh">달성</div>';
    s.gs.forEach(function (g) {
      h += '<div class="lv-gname"><i style="background:' + g.color + '"></i><span>' + esc(g.name) + "<small>주 " + g.target + "회</small></span></div>";
      for (var d = 0; d < 7; d++) {
        var on = !!g.arr[d], fut = addDays(ws, d) > T;
        h += '<button class="lv-cell' + (on ? " on" : "") + (fut && !on ? " fut" : "") + '" style="--c:' + g.color + '" data-lv-g="' + esc(g.id) + '" data-lv-d="' + d + '" aria-pressed="' + on + '" aria-label="' + esc(g.name) + " " + DOW[d] + '요일">' + CHECK + "</button>";
      }
      h += '<div class="lv-gc' + (g.done >= g.target ? " met" : "") + '" style="--c:' + g.color + '">' + g.done + "<small>/" + g.target + "</small></div>";
    });
    $("#lv-grid").innerHTML = h;
    var n = $("#lv-note"); if (document.activeElement !== n) n.value = week(cur).note || "";
  }
  // 주간 할 일: 요일을 정한 것은 due(날짜), 안 정한 것은 week(그 주 월요일)로 둔다. phase "week"는 기간별 목록에 나오지 않는다
  var wk = monday(today()), wkNow = ymd(wk);
  function weekName(ws) { var th = addDays(ws, 3); return (th.getMonth() + 1) + "월 " + Math.ceil(th.getDate() / 7) + "주"; } // 목요일이 든 달의 몇째 주
  function weekTodos(ws) {
    var a = ymd(ws), b = ymd(addDays(ws, 6));
    return todos().filter(function (t) { return t.due ? t.due >= a && t.due <= b : t.week === a; }).sort(function (x, y) { return (x.order || 0) - (y.order || 0); });
  }
  function tick(x) { return '<button class="lv-tick" data-lv-act="tick" data-lv-id="' + esc(x._id) + '" aria-pressed="' + !!x.done + '" aria-label="완료 표시">' + CHECK + "</button>"; }
  function words(x) { return '<span class="lv-tt" data-lv-act="edit" data-lv-id="' + esc(x._id) + '" tabindex="0" title="눌러서 고치기">' + esc(x.text) + "</span>"; }
  function renderWeek() {
    var n = ymd(monday(today()));
    if (n !== wkNow) { if (ymd(wk) === wkNow) wk = parse(n); wkNow = n; } // 켜 둔 채 월요일이 되면 새 주로
    var ws = wk, a = ymd(ws), items = weekTodos(ws), done = items.filter(function (t) { return t.done; }).length, T = ymd(today());
    $("#lv-wtop").innerHTML = '<button class="lv-ib" data-lv-wk="-1" aria-label="이전 주">‹</button><p class="lv-wk">' + weekName(ws) + "<small>" + mdK(ws) + " – " + mdK(addDays(ws, 6)) + "</small></p>" +
      '<button class="lv-ib" data-lv-wk="1" aria-label="다음 주">›</button>' + (a !== wkNow ? '<button class="chip" data-lv-wk="0">이번 주</button>' : "") +
      '<span class="lv-pct">' + done + " / " + items.length + " 완료</span>";
    var last = addDays(ws, -7), left = a === wkNow ? weekTodos(last).filter(function (t) { return !t.done; }) : [], was = $("#lv-left details");
    $("#lv-left").innerHTML = !left.length ? "" : '<details class="lv-col"' + (was && was.open ? " open" : "") + "><summary>지난주(" + weekName(last) + ")에 남은 일 " + left.length + "개</summary><ul>" + left.map(function (x) {
      return '<li class="lv-todo">' + tick(x) + '<span class="lv-tt lv-ro">' + esc(x.text) + '</span><button class="chip" data-lv-act="pull" data-lv-id="' + esc(x._id) + '">이번 주로</button></li>';
    }).join("") + "</ul>" + (left.length > 1 ? '<button class="chip" id="lv-pull">모두 이번 주로</button>' : "") + "</details>";
    var opts = DOW.map(function (d, i) { var x = addDays(ws, i); return '<option value="' + ymd(x) + '">' + md(x) + "(" + d + ")</option>"; }).join("");
    // 다시 그려도 적던 글과 커서는 그대로
    var keep = {}, f = document.activeElement, on = f && f.parentNode && f.parentNode.getAttribute && f.parentNode.getAttribute("data-lv-day");
    $$(".lv-qa").forEach(function (q) { keep[q.getAttribute("data-lv-day")] = q.firstChild.value; });
    $("#lv-wdays").innerHTML = [-1, 0, 1, 2, 3, 4, 5, 6].map(function (i) {
      var day = i < 0 ? "" : ymd(addDays(ws, i)), key = day || "w" + a;
      return '<section class="lv-col' + (day === T ? " cur" : "") + '"><div class="lv-ch"><h3>' + (i < 0 ? "이번 주 안에" : md(addDays(ws, i)) + "(" + DOW[i] + ")") + (day === T ? " <em>오늘</em>" : "") + "</h3></div><ul>" +
        items.filter(function (x) { return (x.due || "") === day; }).map(function (x) {
          var ph = PHASES.filter(function (p) { return x.phase !== "week" && p.id === (x.phase || "now"); })[0];
          return '<li class="lv-todo' + (x.done ? " done" : "") + '">' + tick(x) + words(x) + (ph ? '<span class="lv-due">' + ph.name + "</span>" : "") +
            '<select class="lv-mv" data-lv-mv="' + esc(x._id) + '" aria-label="옮기기·삭제" title="옮기기·삭제"><option value="">⋯</option>' + opts + '<option value="none">요일 안 정함</option><option value="next">다음 주로</option><option value="del">삭제</option></select></li>';
        }).join("") + '</ul><form class="lv-qa" data-lv-day="' + key + '"><input maxlength="120" placeholder="＋ 할 일" aria-label="' + (i < 0 ? "이번 주 안에" : md(addDays(ws, i)) + " " + DOW[i] + "요일") + ' 할 일 추가" autocomplete="off"></form></section>';
    }).join("");
    $$(".lv-qa").forEach(function (q) { var k = q.getAttribute("data-lv-day"); if (keep[k]) q.firstChild.value = keep[k]; if (k === on) q.firstChild.focus(); });
  }
  function onDayAdd(e) {
    e.preventDefault();
    var k = e.target.getAttribute("data-lv-day"), inp = e.target.firstChild, text = inp.value.trim(); if (!text) return;
    inp.value = "";
    put("t_" + uid(), { text: text, phase: "week", due: k[0] === "w" ? null : k, week: k[0] === "w" ? k.slice(1) : null, done: false, order: Date.now() });
  }
  function moveTodo(t, to) {
    var next = function (s) { return ymd(addDays(parse(s), 7)); };
    if (to === "next") put(t._id, Object.assign({}, t, t.due ? { due: next(t.due) } : { week: next(t.week) }));
    else put(t._id, Object.assign({}, t, to === "none" ? { due: null, week: ymd(wk) } : { due: to, week: null }));
    if (to === "next") toast("다음 주로 옮겼어요", function () { put(t._id, t); });
  }
  function pullTodos(list) {
    list.forEach(function (t) { put(t._id, Object.assign({}, t, { due: null, week: wkNow }), true); }); refresh();
    toast(list.length + "개를 이번 주로 옮겼어요", function () { list.forEach(function (t) { put(t._id, t, true); }); refresh(); });
  }
  function renderTodo() {
    var all = todos().filter(function (t) { return t.phase !== "week"; }), done = all.filter(function (t) { return t.done; }).length;
    $("#lv-tdone").textContent = done + " / " + all.length;
    $("#lv-tbar").style.width = (all.length ? done / all.length * 100 : 0) + "%";
    var a = document.activeElement; if (a && a.classList && a.classList.contains("lv-ted") && !a.dataset.closing) return;
    renderWeek();
    var pn = phaseNow(), t = ymd(today());
    $("#lv-cols").innerHTML = PHASES.map(function (p) {
      var items = all.filter(function (x) { return (x.phase || "now") === p.id; }).sort(function (a, b) { return (!!a.done - !!b.done) || ((a.order || 0) - (b.order || 0)); });
      var dn = items.filter(function (x) { return x.done; }).length;
      return '<section class="lv-col' + (p.id === pn ? " cur" : "") + '"><div class="lv-ch"><h3>' + p.name + (p.id === pn ? " <em>지금</em>" : "") + "</h3><small>" + p.sub + " · " + dn + "/" + items.length + ' 완료</small></div><div class="lv-bar"><i style="width:' + (items.length ? dn / items.length * 100 : 0) + '%"></i></div><ul>' +
        (items.map(function (x) {
          return '<li class="lv-todo' + (x.done ? " done" : "") + '">' + tick(x) + words(x) +
            (/^\d{4}-\d{2}-\d{2}$/.test(x.due || "") ? '<span class="lv-due' + (!x.done && x.due <= t ? " late" : "") + '">' + md(parse(x.due)) + "</span>" : "") +
            '<button class="lv-x" data-lv-act="del" data-lv-id="' + esc(x._id) + '" aria-label="삭제">×</button></li>';
        }).join("") || '<li class="lv-empty">아직 할 일이 없어요</li>') + "</ul></section>";
    }).join("");
  }
  function renderReport() {
    var s = stats(cur), p = Math.round(s.pct * 100), C = 2 * Math.PI * 52, ws = wStart(cur), we = addDays(ws, 6);
    $("#lv-rt").textContent = p >= 100 ? (cur + 1) + "주차, 목표를 모두 채웠어요" : p >= 70 ? (cur + 1) + "주차, 거의 다 왔어요" : p > 0 ? (cur + 1) + "주차, " + p + "% 진행 중" : (cur + 1) + "주차, 첫 체크를 기다리는 중";
    $("#lv-ring").innerHTML = '<svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="52" fill="none" stroke="var(--panel)" stroke-width="12"/>' +
      (s.pct > 0 ? '<circle cx="60" cy="60" r="52" fill="none" stroke="var(--accent)" stroke-width="12" stroke-linecap="round" stroke-dasharray="' + (C * Math.min(1, s.pct)).toFixed(1) + " " + C.toFixed(1) + '" transform="rotate(-90 60 60)"/>' : "") +
      "</svg><div><b>" + p + "%</b><span>주간 달성률</span></div>";
    var active = [0, 1, 2, 3, 4, 5, 6].filter(function (d) { return s.gs.some(function (g) { return g.arr[d]; }); }).length;
    var a = ymd(ws), b = ymd(we);
    var wt = todos().filter(function (t) { return t.done && t.doneAt && t.doneAt >= a && t.doneAt <= b; }).length;
    var best = s.gs.filter(function (g) { return g.done > 0; }).sort(function (x, y) { return y.done / y.target - x.done / x.target; })[0];
    $("#lv-figs").innerHTML = '<div class="lv-fig"><b>' + s.checks + "<small>회</small></b><span>이번 주 체크</span></div>" +
      '<div class="lv-fig"><b>' + active + "<small>/7일</small></b><span>무언가 해낸 날</span></div>" +
      '<div class="lv-fig"><b>' + wt + "<small>개</small></b><span>이번 주 끝낸 할 일</span></div>" +
      '<div class="lv-fig best"><b>' + (best ? esc(best.name) : "아직 없음") + "</b><span>가장 꾸준했던 목표</span></div>";
    var met = s.gs.filter(function (g) { return g.done >= g.target; }).length;
    $("#lv-gtitle").textContent = "목표 " + s.gs.length + "개 중 " + met + "개 달성";
    $("#lv-gbars").innerHTML = s.gs.map(function (g) {
      return '<div class="lv-gb"><div class="lv-gbh"><span><i style="background:' + g.color + '"></i>' + esc(g.name) + "</span><b>" + g.done + " / " + g.target + (g.done >= g.target ? " · 달성" : "") + "</b></div>" +
        '<div class="lv-gbt"><i style="width:' + Math.min(100, g.done / g.target * 100) + "%;background:" + g.color + '"></i></div>' +
        '<div class="lv-dots">' + DOW.map(function (d, k) { return '<span class="' + (g.arr[k] ? "on" : "") + '" style="--c:' + g.color + '">' + d + "</span>"; }).join("") + "</div></div>";
    }).join("");
    var st = set(), A = parse(st.start), B = parse(st.back), D = parse(st.daycare), T = today(), tot = Math.max(1, days(A, B));
    var pos = function (d) { return Math.min(100, Math.max(0, days(A, d) / tot * 100)); };
    $("#lv-timeline").innerHTML = '<div class="lv-tlbar"><i style="width:' + pos(T) + '%"></i><em class="m" style="left:' + pos(D) + '%"></em><em class="now" style="left:' + pos(T) + '%" title="오늘"></em></div>' +
      '<div class="lv-tll"><span>휴직 시작<br><b>' + mdK(A) + '</b></span><span style="left:' + pos(D) + '%">어린이집<br><b>' + mdK(D) + "</b></span><span>복직<br><b>" + mdK(B) + "</b></span></div>";
    var n = NW(), tw = Math.floor(days(W0(), T) / 7), dw = Math.floor(days(W0(), D) / 7), h = "";
    for (var k = 0; k < n; k++) {
      var pk = Math.round(stats(k).pct * 100);
      h += '<button class="lv-wcol' + (k === cur ? " sel" : "") + (k >= dw ? " dc" : "") + '" data-lv-goto="' + k + '" aria-label="' + (k + 1) + "주차 " + pk + '%"><span class="lv-wv">' + (k <= tw || pk ? pk + "%" : "") + '</span><span class="lv-wbar"><i style="height:' + pk + '%"></i></span><span class="lv-wl">' + (k + 1) + "</span></button>";
    }
    var W = $("#lv-weeks"); W.style.setProperty("--n", n); W.innerHTML = h;
    var allGoals = new Map();
    goals().forEach(function (g) { allGoals.set(g.id, g); });
    for (var i = n - 1; i >= 0; i--) {
      goals(week(i).goals).forEach(function (g) { if (!allGoals.has(g.id)) allGoals.set(g.id, g); });
    }
    $("#lv-totals").innerHTML = Array.from(allGoals.values()).map(function (g) {
      var c = 0; for (var k = 0; k < n; k++) c += cnt((week(k).checks || {})[g.id]);
      return '<div class="lv-tot" style="--c:' + g.color + '"><b>' + c + "<small>회</small></b><span>" + esc(g.name) + "</span></div>";
    }).join("");
    var note = (week(cur).note || "").trim();
    $("#lv-quote").innerHTML = note ? '<blockquote class="lv-quote">“' + esc(note) + "”<small>" + (cur + 1) + "주차 회고</small></blockquote>" : "";
  }

  // ---------- 동작 ----------
  var tt;
  function toast(msg, undo) {
    var el = $("#lv-toast");
    if (!el) { el = document.createElement("div"); el.id = "lv-toast"; el.className = "lv-toast"; el.setAttribute("role", "status"); document.body.appendChild(el); }
    el.innerHTML = "<span>" + msg + "</span>" + (undo ? '<button type="button">되돌리기</button>' : "");
    if (undo) el.querySelector("button").onclick = function () { undo(); el.hidden = true; };
    el.hidden = false; clearTimeout(tt); tt = setTimeout(function () { el.hidden = true; }, 5000);
  }
  function toggle(gid, d) {
    var id = wId(cur), w = week(cur), a = ((w.checks || {})[gid] || []).slice(0, 7);
    while (a.length < 7) a.push(0);
    a[d] = a[d] ? 0 : 1;
    var checks = Object.assign({}, w.checks || {}); checks[gid] = a;
    put(id, Object.assign({}, w, { checks: checks }));
  }
  function startEdit(span) {
    var id = span.getAttribute("data-lv-id"), t = todos().filter(function (x) { return x._id === id; })[0]; if (!t) return;
    var inp = document.createElement("input"); inp.className = "lv-ted"; inp.value = t.text; inp.maxLength = 120; inp.setAttribute("aria-label", "할 일 고치기");
    span.replaceWith(inp); inp.focus(); inp.select();
    var fin = false;
    var end = function (save) { if (fin) return; fin = true; inp.dataset.closing = "1"; var v = inp.value.trim(); if (save && v && v !== t.text) put(id, Object.assign({}, t, { text: v })); else renderTodo(); };
    inp.addEventListener("keydown", function (e) { if (e.isComposing) return; if (e.key === "Enter") { e.preventDefault(); end(true); } else if (e.key === "Escape") end(false); });
    inp.addEventListener("blur", function () { end(true); });
  }
  var nt = null, nArgs = null;
  function flushNote() { if (nt) { clearTimeout(nt); nt = null; var i = nArgs[0]; put(wId(i), Object.assign({}, week(i), { note: nArgs[1] }), true); } }
  function onNote(e) { nArgs = [cur, e.target.value]; clearTimeout(nt); nt = setTimeout(flushNote, 700); }
  function onAdd(e) {
    e.preventDefault();
    var text = $("#lv-add-text").value.trim(); if (!text) { $("#lv-add-text").focus(); return; }
    put("t_" + uid(), { text: text, phase: $("#lv-add-phase").value, due: $("#lv-add-due").value || null, done: false, order: Date.now() });
    $("#lv-add-text").value = ""; $("#lv-add-due").value = ""; $("#lv-add-text").focus();
  }

  document.addEventListener("click", function (e) {
    if (!e.target.closest || !e.target.closest("#lv")) return;
    var x;
    if ((x = e.target.closest("[data-lv-go]"))) { flushNote(); location.hash = "leave/" + x.getAttribute("data-lv-go"); return; }
    if ((x = e.target.closest("[data-lv-w]"))) { flushNote(); var v = +x.getAttribute("data-lv-w"); cur = v === 0 ? nowW() : clampW(cur + v); refresh(); return; }
    if ((x = e.target.closest("[data-lv-wk]"))) { var m = +x.getAttribute("data-lv-wk"); wk = m ? addDays(wk, 7 * m) : monday(today()); refresh(); return; }
    if (e.target.closest("#lv-pull")) { pullTodos(weekTodos(addDays(wk, -7)).filter(function (t) { return !t.done; })); return; }
    if ((x = e.target.closest("[data-lv-goto]"))) { cur = clampW(+x.getAttribute("data-lv-goto")); refresh(); return; }
    if ((x = e.target.closest(".lv-cell"))) { toggle(x.getAttribute("data-lv-g"), +x.getAttribute("data-lv-d")); return; }
    if (e.target.closest("#lv-edit-goals")) { openGoals(); return; }
    if (e.target.closest("#lv-set")) { openSet(); return; }
    if ((x = e.target.closest("[data-lv-act]"))) {
      var id = x.getAttribute("data-lv-id"), t = todos().filter(function (y) { return y._id === id; })[0]; if (!t) return;
      var act = x.getAttribute("data-lv-act");
      if (act === "tick") put(id, Object.assign({}, t, { done: !t.done, doneAt: t.done ? null : ymd(today()) }));
      else if (act === "del") delTodo(t);
      else if (act === "pull") pullTodos([t]);
      else if (act === "edit") startEdit(x);
    }
  });
  function delTodo(t) { put(t._id, Object.assign({}, t, { deleted: true })); toast("할 일을 지웠어요", function () { put(t._id, Object.assign({}, t, { deleted: false })); }); }
  document.addEventListener("change", function (e) {
    var id = e.target.getAttribute && e.target.getAttribute("data-lv-mv"), t = id && todos().filter(function (y) { return y._id === id; })[0]; if (!t) return;
    if (e.target.value === "del") delTodo(t); else moveTodo(t, e.target.value);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.classList && e.target.classList.contains("lv-tt")) { e.preventDefault(); startEdit(e.target); }
  });

  // 폰에서 적거나 체크한 것은 inbox.py가 파일에 적어 둔다. 화면을 열거나 앱으로 돌아올 때 더 새로운 것만 가져온다
  function pullFile() {
    var s = document.createElement("script"); s.src = "data/leave-data.js?t=" + Date.now();
    s.onload = function () {
      var f = window.LEAVE || {}, ids = Object.keys(f).filter(function (id) { return ID_RE.test(id) && (f[id]._t || 0) > ((docs[id] || {})._t || 0); });
      s.remove(); if (!ids.length) return;
      ids.forEach(function (id) { apply(id, f[id]); }); saveLocal(); refresh();
    };
    s.onerror = function () { s.remove(); };
    document.head.appendChild(s);
  }
  // 창을 보고 있는 동안에도 (index.html의 pullMarks가 10초마다 부른다). 칸에 적던 것이 있으면 건드리지 않는다
  window.pullLeave = function () {
    var a = document.activeElement, typing = a && a.closest("#lv") && (a.isContentEditable || (a.matches("textarea, input:not([type=checkbox]):not([type=radio])") && a.value));
    if ($("#lv") && !typing) pullFile();
  };

  // ---------- 목표 편집 · 기간 설정 ----------
  var draft = [];
  function dlg(id, html) {
    var d = document.getElementById(id);
    if (!d) { d = document.createElement("dialog"); d.id = id; d.className = "lv-dlg"; document.body.appendChild(d); }
    d.innerHTML = html; return d;
  }
  function drawGoals() {
    $("#lv-glist").innerHTML = draft.map(function (g, i) {
      return '<div class="lv-grow"><span class="lv-sw" style="background:' + col(g.color) + '"></span><input data-i="' + i + '" data-f="name" value="' + esc(g.name) + '" maxlength="30" placeholder="목표 이름" aria-label="목표 이름">' +
        '<label class="lv-tg">주<input data-i="' + i + '" data-f="target" type="number" min="1" max="7" value="' + g.target + '" aria-label="주간 목표 횟수">회</label><button type="button" class="lv-x" data-rm="' + i + '" aria-label="목표 삭제">×</button></div>';
    }).join("");
  }
  function openGoals() {
    flushNote();
    draft = goals().map(function (g) { return Object.assign({}, g); });
    var d = dlg("lv-dlg-goals", '<h3>목표 편집</h3><p class="lv-sample">이번 주부터 적용해요. 지난주의 목표와 달성률은 유지돼요.</p><div id="lv-glist"></div><button type="button" class="chip" id="lv-gadd">+ 목표 추가</button>' +
      '<div class="lv-dact"><button type="button" class="chip" id="lv-gcancel">취소</button><button type="button" class="lv-pri" id="lv-gsave">저장</button></div>');
    drawGoals();
    $("#lv-glist").oninput = function (e) { var i = +e.target.getAttribute("data-i"), f = e.target.getAttribute("data-f"); if (!draft[i] || !f) return; draft[i][f] = f === "target" ? Math.min(7, Math.max(1, +e.target.value || 1)) : e.target.value; };
    $("#lv-glist").onclick = function (e) { var r = e.target.closest("[data-rm]"); if (r) { draft.splice(+r.getAttribute("data-rm"), 1); drawGoals(); } };
    $("#lv-gadd").onclick = function () {
      if (draft.length >= 8) return;
      var used = draft.map(function (g) { return g.color; });
      draft.push({ id: "g" + uid(), name: "", target: 3, color: COLORS.filter(function (c) { return used.indexOf(c) < 0; })[0] || COLORS[draft.length % COLORS.length] });
      drawGoals(); var last = $("#lv-glist").lastElementChild; if (last) last.querySelector("input").focus();
    };
    $("#lv-gcancel").onclick = function () { d.close(); };
    $("#lv-gsave").onclick = function () {
      var list = draft.map(function (g) { return { id: g.id, name: String(g.name).trim(), target: g.target, color: g.color }; }).filter(function (g) { return g.name; });
      if (!list.length) { toast("목표를 하나 이상 적어 주세요."); return; }
      // 예전 기록에는 목표가 없다. 목표를 바꾸기 직전, 지난 주별 기록에 당시 기준을 한 번만 보관한다.
      var cutoff = "w" + ymd(monday(today())), previous = goals();
      Object.keys(S.weeks).forEach(function (id) {
        var w = S.weeks[id];
        if (id < cutoff && !w.goals) put(id, Object.assign({}, w, { goals: previous }), true);
      });
      put("goals", { list: list }); d.close();
    };
    d.showModal();
  }
  function openSet() {
    var s = set();
    var d = dlg("lv-dlg-set", '<h3>기간 설정</h3><label class="lv-field">휴직 시작일<input id="lv-s-start" type="date"></label>' +
      '<label class="lv-field">어린이집 입소일<input id="lv-s-day" type="date"></label><label class="lv-field">복직일<input id="lv-s-back" type="date"></label>' +
      '<p class="lv-err" id="lv-serr"></p><div class="lv-dact"><button type="button" class="chip" id="lv-scancel">취소</button><button type="button" class="lv-pri" id="lv-ssave">저장</button></div>');
    $("#lv-s-start").value = s.start; $("#lv-s-day").value = s.daycare; $("#lv-s-back").value = s.back;
    $("#lv-scancel").onclick = function () { d.close(); };
    $("#lv-ssave").onclick = function () {
      var v = { start: $("#lv-s-start").value, daycare: $("#lv-s-day").value, back: $("#lv-s-back").value };
      if (!v.start || !v.back || v.back <= v.start) { $("#lv-serr").textContent = "복직일은 휴직 시작일보다 뒤여야 해요."; return; }
      if (!v.daycare) v.daycare = v.back;
      put("settings", v); cur = nowW(); d.close(); refresh();
    };
    d.showModal();
  }

  // index.html의 route()가 부른다: #leave, #leave/todo, #leave/report
  window.renderLeave = function (sub) {
    var v = VIEWS[sub] ? sub : "check";
    var el = $("#lv");
    if (!el || el.getAttribute("data-view") !== v) { flushNote(); view = v; skeleton(); }
    refresh();
    if (native) pullFile();
  };
})();
