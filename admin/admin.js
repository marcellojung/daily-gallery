/* 관리 탭(#admin): 상태 모아 보기 · 바로 실행 · 설정(주기·켜고 끄기) · 채널 상태 · 로그
 * 데이터 관리(#admin/data): DB 현황(gallery.db · market.db · 폴더) + 영상·글 표(예전 '데이터 표' 탭, index.html의 renderDataTable)
 * 앱(맥): {action: "admin", req, payload} → scripts/admin.py --json → window.onAdminData(req, 결과)
 *         수집 실행 버튼은 기존 {action: "update", target}을 쓰고, 자동 수집 시각을 바꾸면 {action: "schedule"}로 launchd를 다시 등록한다.
 * 브라우저로 열면 바꿀 수 없다는 안내만 보인다.
 * 설정 항목·기본값·범위는 scripts/common.py의 SETTINGS_SCHEMA 한 곳에 있다(이 화면은 그 목록으로 그린다).
 */
(function () {
  "use strict";
  var native = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.gallery);
  var S = null, busy = {}, reqN = 0, pend = {}, draft = {}, fieldErr = {}, logState = { name: "", text: "", lines: 200 }, kisOut = "", lastMsg = "";
  var upd = { busy: false, target: "" };

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function onTab() { return location.hash.indexOf("#admin") === 0; }
  function view() { if (location.hash === "#admin/subscriptions") return "subscriptions"; return location.hash.indexOf("#admin/data") === 0 ? "data" : "main"; }
  function $(id) { return document.getElementById(id); }
  function toast(html) {
    var old = document.querySelector(".toast"); if (old) old.remove();
    var t = document.createElement("div"); t.className = "toast"; t.innerHTML = html;
    document.body.appendChild(t); setTimeout(function () { t.remove(); }, 3600);
  }
  function size(n) { if (n == null) return "—"; if (n >= 1 << 30) return (n / (1 << 30)).toFixed(1) + "GB"; if (n >= 1 << 20) return (n / (1 << 20)).toFixed(1) + "MB"; if (n >= 1024) return Math.round(n / 1024) + "KB"; return n + "B"; }
  function when(iso) {
    if (!iso) return "—";
    var t = Date.parse(iso); if (isNaN(t)) return esc(iso);
    var s = Math.round((Date.now() - t) / 1000), ab = Math.abs(s), d = new Date(t);
    var hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    var md = (d.getMonth() + 1) + "/" + d.getDate();
    var rel = ab < 60 ? "방금" : ab < 3600 ? Math.round(ab / 60) + "분" : ab < 86400 ? Math.round(ab / 3600) + "시간" : Math.round(ab / 86400) + "일";
    return md + " " + hm + ' <small>(' + (s >= 0 ? rel + (rel === "방금" ? "" : " 전") : rel + " 뒤") + ")</small>";
  }
  function dot(ok, warn) { return '<i class="ad-dot ' + (ok ? "ok" : warn ? "wn" : "no") + '"></i>'; }

  // ---------------------------------------------------------------- 앱과 주고받기
  function call(payload, cb, timeout) {
    if (!native) { cb({ ok: false, error: "관리 탭은 맥 앱에서만 동작해요" }); return; }
    var r = ++reqN; pend[r] = cb;
    window.webkit.messageHandlers.gallery.postMessage({ action: "admin", req: r, payload: payload });
    setTimeout(function () { if (pend[r]) { delete pend[r]; cb({ ok: false, error: "앱이 답하지 않아요 — 앱을 새로 빌드했는지(앱 만들기.command) 확인해 주세요" }); } }, timeout || 60000);
  }
  window.onAdminData = function (req, res) { var cb = pend[req]; delete pend[req]; if (cb) cb(res || { ok: false }); };
  function loadStatus(quiet) {
    if (busy.status) return;
    busy.status = true; if (!quiet) paint();
    call({ op: "status" }, function (res) {
      busy.status = false;
      if (res.ok) { S = res.status; lastMsg = ""; } else lastMsg = res.error || "상태를 읽지 못했어요";
      if (onTab()) paint();
    }, 30000);
  }
  // 수집 실행 상태(스피너): index.html의 onUpdateState를 감싸서 함께 받는다
  function hookUpdateState() {
    if (window.onUpdateState && !window.onUpdateState.__admin) {
      var prev = window.onUpdateState;
      var f = function (s) { prev(s); var was = upd.busy; upd = s || upd; if (onTab()) { paintRun(); if (was && !upd.busy) loadStatus(true); } };
      f.__admin = true; window.onUpdateState = f;
    }
  }

  // ---------------------------------------------------------------- 그리기
  function card(title, body, cls) { return '<section class="ad-card ' + (cls || "") + '"><h3>' + title + "</h3>" + body + "</section>"; }
  function kv(rows) { return '<dl class="ad-kv">' + rows.filter(Boolean).map(function (r) { return "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>"; }).join("") + "</dl>"; }

  function statusCards() {
    if (!S) return '<div class="ad-empty">' + (busy.status ? "상태를 읽는 중…" : esc(lastMsg || "상태를 아직 못 읽었어요")) + "</div>";
    var u = S.update, L = u.last || {}, m = S.market, cfg = S.settings, t = S.tools, ld = u.launchd || {};
    var times = (cfg.update_times || []).join(" · ");
    var ldOk = cfg.auto_update ? ld.registered && ld.times.join(",") === (cfg.update_times || []).join(",") : !ld.registered;
    var ldTxt = cfg.auto_update ? (ld.registered ? (ldOk ? "등록됨 " + esc(ld.times.join(" · ")) : "등록된 시각(" + esc(ld.times.join(" · ") || "?") + ")이 설정과 달라요 — 앱을 다시 열면 맞춰져요") : "등록 안 됨 — 앱을 다시 열어 주세요")
      : (ld.registered ? "꺼야 하는데 등록돼 있어요 — 앱을 다시 열어 주세요" : "꺼짐");
    var errs = L.channel_errors || [];
    var collect = card(dot(!errs.length && L.ran_at, errs.length) + "유튜브·블로그 수집", kv([
      ["마지막 실행", when(L.ran_at) + (L.source ? " · " + (L.source === "schedule" ? "자동" : L.source === "app" ? "앱" : "수동") : "")],
      ["마지막 성공", when(L.last_success_at)],
      ["결과", "새 " + (L.new_videos || 0) + " · 요약 " + (L.summarized || 0) + " · 대기 " + u.queue + (L.failed && L.failed.length ? " · 요약 실패 " + L.failed.length : "")],
      errs.length ? ["수집 실패", '<span class="ad-bad">' + esc(errs.join(", ")) + "</span>"] : null,
      ["자동 수집", cfg.auto_update ? esc(times) : "꺼짐"],
      ["다음 예정", u.next.length ? u.next.map(function (x) { return when(x); }).join("<br>") : "—"],
      ["예약 등록", dot(ldOk, true) + ldTxt],
      u.running ? ["지금", '<span class="ad-run">실행 중 · ' + esc(u.running.target) + " (" + esc(u.running.source) + ")</span>"] : null,
    ]));
    var tools = card(dot(t.claude && t.yt_dlp, t.claude || t.yt_dlp) + "요약 도구", kv([
      ["Claude Code", t.claude ? dot(true) + "있음" : dot(false) + "없음 <small>— 없으면 Claude 예약 작업이 요약해요</small>"],
      ["yt-dlp (자막)", t.yt_dlp ? dot(true) + "있음" : dot(false, true) + "없음 <small>brew install yt-dlp deno</small>"],
      ["deno", t.deno ? dot(true) + "있음" : dot(false, true) + "없음"],
      ["요약 파일", (u.summaries || 0).toLocaleString() + "개"],
      ["자막 로그인", esc(cfg.youtube_cookies_browser)],
    ]));
    var bs = m.by_source || {}, k = m.kis || {}, nErr = Object.keys(m.errors || {}).length;
    var age = m.updated_at ? (Date.now() - Date.parse(m.updated_at)) / 1000 : 1e9;
    var market = card(dot(age < cfg.market_period_sec * 3 && !k.error, age < 3600) + "투자 시세", kv([
      ["마지막 갱신", when(m.updated_at) + (m.took != null ? " · " + m.took + "초" : "")],
      ["주기", cfg.market_period_sec + "초" + (cfg.market_background ? " · 탭 밖에서도" : " · 투자 탭을 볼 때만")],
      ["받은 종목", (m.count || 0) + "개 · 한투 " + (bs.kis || 0) + " · 업비트 " + (bs.upbit || 0) + " · 야후 " + (bs.yahoo || 0) + (m.stale ? " · 지난 값 " + m.stale : "")],
      ["한투", k.off ? "꺼짐(설정)" : !k.kis_env ? dot(false) + "kis.env 없음" : k.error ? dot(false) + esc(k.error) : dot(true) + "호출 " + (k.calls || 0) + "번" + (k.errors ? " · 오류 " + k.errors : "")],
      ["한투 토큰", k.token_exp ? "만료 " + when(k.token_exp) : "—"],
      ["Yahoo", !cfg.source_yahoo ? "꺼짐(설정)" : m.yahoo && m.yahoo.pause_until ? dot(false, true) + "429로 쉬는 중 ~" + when(m.yahoo.pause_until) : "마지막 " + when(m.yahoo && m.yahoo.last_at)],
      ["뉴스", (m.news || 0) + "개 · " + when(m.news_at)],
      ["이름 목록", (m.names && m.names.count ? m.names.count.toLocaleString() + "개 · " + when(m.names.at) : "아직 없음")],
      nErr ? ["못 받은 종목", '<details><summary>' + nErr + "개</summary>" + Object.keys(m.errors).map(function (s) { return "<div><code>" + esc(s) + "</code> " + esc(m.errors[s]) + "</div>"; }).join("") + "</details>"] : null,
    ]));
    var ig = S.infographics || {};
    var info = card(dot(ig.age != null && ig.age < 86400 * 1.2, ig.count) + "시황 인포그래픽", kv([
      ["저장된 것", (ig.count || 0) + "개"], ["최신", esc(ig.latest || "—") + (ig.age != null ? " <small>(" + Math.round(ig.age / 3600) + "시간 전 저장)</small>" : "")],
      ["저장하는 곳", "Claude 예약 작업 '데일리 갤러리 인포그래픽 보관'이 07:52·19:52에 <code>infographics/</code>로"],
    ]));
    var arc = (S.archives || []).filter(function (a) { return a && a.name; });
    var archive = card(dot(true) + "블로그 보관", arc.length ? arc.map(function (a) {
      var pf = a.total ? Math.round(a.fetched / a.total * 100) : 0, pd = a.total ? Math.round(a.digested / a.total * 100) : 0;
      return '<div class="ad-arc"><b>' + esc(a.name) + "</b> <small>" + esc(a.since || "") + " 이후 " + (a.total || 0) + "개" + (cfg.blog_archive ? "" : " · 꺼짐") + "</small>" +
        '<div class="ad-bar"><i style="width:' + pf + '%"></i></div><small>원문 ' + pf + "% · 요약 " + pd + "%" + (a.note_built_at ? " · 노트 " + esc(String(a.note_built_at).slice(5, 10)) : "") + "</small></div>";
    }).join("") : '<div class="ad-muted">보관하는 블로그가 없어요 (blogs.md 세 번째 칸에 <code>보관 날짜</code>)</div>');
    var db = S.db || {}, st = S.storage || {};
    var storage = card(dot(true) + "저장소", kv([
      ["DB", size(db.size) + (db.error ? " · " + esc(db.error) : "")],
      ["영상·글", (db.videos != null ? db.videos.toLocaleString() : "—") + "개 · 봤음 " + (db.watched || 0) + " · 좋아요 " + (db.liked || 0)],
      ["내 아이디어", (db.notes || 0) + "개"],
      ["폴더", "data " + size(st.data) + " · youtube " + size(st.youtube) + " · archive " + size(st.archive)],
    ]));
    return '<div class="ad-cards">' + collect + market + tools + info + archive + storage + "</div>";
  }

  // ---------------------------------------------------------------- 데이터 관리
  function ymd(d) { return d ? String(d).slice(0, 10).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") : "—"; }
  function dataCards() {
    var db = (S && S.db) || {}, m = (S && S.mdb) || {}, st = (S && S.storage) || {}, u = (S && S.update) || {}, ig = (S && S.infographics) || {};
    if (!S) return '<div class="ad-cards" id="ad-dcards"><div class="ad-empty">' + (native ? (busy.status ? "현황을 읽는 중…" : esc(lastMsg || "현황을 아직 못 읽었어요")) : "DB 현황은 맥 앱에서 보여요. 아래 표는 브라우저에서도 볼 수 있어요.") + "</div></div>";
    var g = card(dot(!db.error && db.size, true) + "영상·글 DB <small class=\"ad-muted\">data/gallery.db</small>", kv([
      ["크기", size(db.size) + (db.error ? ' · <span class="ad-bad">' + esc(db.error) + "</span>" : "")],
      ["영상·글", (db.videos != null ? db.videos.toLocaleString() : "—") + "개" + (db.blogs != null ? " <small>(블로그 " + db.blogs.toLocaleString() + ")</small>" : "")],
      ["봤음 · 좋아요", (db.watched || 0).toLocaleString() + " · " + (db.liked || 0).toLocaleString()],
      ["기간", ymd(db.first) + " ~ " + ymd(db.last)],
      ["내 아이디어", (db.notes || 0) + "개"],
      ["인포그래픽", (db.infographics != null ? db.infographics : ig.count || 0) + "개"],
      ["요약 대기", (u.queue || 0) + "개"],
    ]));
    var mk = card(dot(m.size && !m.error, true) + "투자 기록 DB <small class=\"ad-muted\">data/market.db</small>", m.size ? kv([
      ["크기", size(m.size) + (m.error ? ' · <span class="ad-bad">' + esc(m.error) + "</span>" : "")],
      ["국내 선물 미결제", (m.kr_rows || 0).toLocaleString() + "건 · " + (m.kr_days || 0) + "일 <small>(" + ymd(m.kr_first) + " ~ " + ymd(m.kr_last) + ")</small>"],
      ["마지막 기록", when(m.kr_at)],
      ["CFTC 주간", (m.cot_rows || 0).toLocaleString() + "건 · " + (m.cot_prods || 0) + "개 상품 <small>(" + ymd(m.cot_first) + " ~ " + ymd(m.cot_last) + ")</small>"],
      ["마지막으로 받음", when(m.cot_at) + (m.cot_error ? '<br><span class="ad-bad">' + esc(m.cot_error) + "</span>" : "")],
      ["뉴스 보관", (m.news_rows || 0).toLocaleString() + "건" + (m.news_rows ? " <small>(" + ymd(m.news_first) + " ~ " + ymd(m.news_last) + ")</small>" : "")],
      ["종목 일봉", (m.bars || 0).toLocaleString() + "건 · " + (m.bars_syms || 0) + "종목" + (m.bars ? " <small>(" + ymd(m.bars_first) + " ~ " + ymd(m.bars_last) + ")</small>" : "")],
      ["부동산 실거래", (m.re_trade || 0).toLocaleString() + "건 매매 · " + (m.re_rent || 0).toLocaleString() + "건 전월세" + (m.re_trade ? " <small>(" + (m.re_regions || 0) + "개 지역 · " + ymd(m.re_first) + " ~ " + ymd(m.re_last) + ")</small>" : "")],
    ]) : '<div class="ad-muted">아직 없어요. 한투 키가 있으면 투자 탭을 볼 때 선물 미결제약정을 기록하며 만들어져요.</div>');
    var ns = (S && S.newsstand) || {};
    var nsc = card(dot(!ns.error && ns.latest === ns.today, ns.count) + "뉴스 스탠드 <small class=\"ad-muted\">data/newsstand/</small>", ns.error ? '<span class="ad-bad">' + esc(ns.error) + "</span>" : kv([
      ["보관한 호", (ns.count || 0) + "개 · " + size(ns.size) + (ns.first ? " <small>(" + ymd(ns.first) + " ~ " + ymd(ns.latest) + ")</small>" : "")],
      ["오늘 호", ns.latest === ns.today ? dot(true) + esc(ymd(ns.today)) + ' <a href="#news">보기 ›</a>' : dot(false, true) + "아직 없음 <small>(뉴스 스탠드 탭을 열거나 바로 실행에서 만들기)</small>"],
      ["마지막 발행", ns.latest_built ? when(ns.latest_built) + (ns.latest_pan > 1 ? " · " + ns.latest_pan + "판" : "") : "—"],
      ["발행 시각", esc((S.settings.newsstand_times || []).join(", ")) + (S.settings.newsstand_auto ? " · 자동" : " · 자동 꺼짐(탭을 열 때)") + " · 보관 " + S.settings.newsstand_keep_days + "일"],
    ]));
    var fd = card(dot(true) + "폴더", kv([
      ["data", size(st.data) + " <small>DB·시세 캐시·로그</small>"],
      ["youtube", size(st.youtube) + " <small>요약 파일 " + (u.summaries || 0).toLocaleString() + "개</small>"],
      ["archive", size(st.archive) + " <small>블로그 보관</small>"],
    ]) + '<div class="ad-muted" style="margin-top:8px;font-size:12.5px">DB 파일은 DB Browser for SQLite 같은 도구로 열어 볼 수 있어요. <code>data/*.json</code> 캐시는 지워도 다시 받아요.</div>');
    return '<div class="ad-cards" id="ad-dcards">' + g + mk + nsc + fd + "</div>";
  }
  function dataView() {
    return dataCards() + '<section class="ad-card ad-wide ad-table"><h3>영상·글 표 <small class="ad-muted">날짜별 현황 · 채널·시청 상태·날짜 필터 · 열 클릭 정렬 · 체크로 봤음 표시</small></h3><div id="ad-data"></div></section>';
  }

  var RUNS = [["youtube", "새 영상·글 확인", "update"], ["retry", "실패한 것 다시 수집", "update"], ["subs", "자막 다시 받기", "update"], ["rebuild", "페이지 다시 만들기", "update"],
    ["market", "시세 지금 받기", "admin"], ["kis-check", "한투 점검", "admin"], ["names", "이름 목록 다시 만들기", "admin"], ["newsstand", "뉴스 스탠드 오늘 호 다시 만들기", "admin"]];
  function runPanel() {
    var b = RUNS.map(function (r) {
      var on = r[2] === "update" ? upd.busy && upd.target === r[0] : busy["run:" + r[0]];
      var dis = !native || (r[2] === "update" ? upd.busy : busy["run:" + r[0]]);
      return '<button class="ad-btn' + (on ? " running" : "") + '" data-ad-run="' + r[0] + '" data-kind="' + r[2] + '"' + (dis ? " disabled" : "") + '><span class="spin"></span>' + esc(r[1]) + "</button>";
    }).join("");
    var msg = upd.busy ? '<div class="ad-muted">' + esc((upd.automatic ? "자동 업데이트 중" : "실행 중") + (upd.text ? " · " + upd.text : "")) + "</div>" : "";
    return '<section class="ad-card ad-wide" id="ad-run"><h3>바로 실행</h3><div class="ad-btns">' + b + "</div>" + msg +
      (kisOut ? '<details open><summary>한투 점검 결과</summary><pre class="ad-pre">' + esc(kisOut) + "</pre></details>" : "") + "</section>";
  }
  function manualPanel() {
    var b = native
      ? '<button class="ad-btn primary' + (busy.manual ? " running" : "") + '" data-ad="manual-save"' + (busy.manual ? " disabled" : "") + '><span class="spin"></span>⬇ 다운로드</button>' +
        '<button class="ad-btn" data-ad="manual-open">브라우저로 열기</button>'
      : '<a class="ad-btn primary" href="docs/manual.html" download="데일리 갤러리 사용설명서.html">⬇ 다운로드</a><a class="ad-btn" href="docs/manual.html" target="_blank" rel="noopener">열기</a>';
    return '<section class="ad-card ad-wide" id="ad-man"><h3>사용설명서 <small class="ad-muted">탭별 기능 · 차트 · 선물 미결제약정 · 설정 · 문제 해결을 간단히 정리한 HTML 한 장</small></h3>' +
      '<div class="ad-btns">' + b + '</div>' + (manMsg ? '<div class="ad-muted">' + manMsg + "</div>" : "") + "</section>";
  }
  var manMsg = "";
  function paintRun() { var el = $("ad-run"); if (el) el.outerHTML = runPanel(); }

  function field(s) {
    var v = s.key in draft ? draft[s.key] : S.settings[s.key], id = "ad-f-" + s.key, inp;
    if (s.type === "bool") inp = '<label class="ad-sw"><input type="checkbox" id="' + id + '" data-key="' + s.key + '"' + (v ? " checked" : "") + '><i></i></label>';
    else if (s.type === "int" || s.type === "float") inp = '<input class="ad-in num" type="number" id="' + id + '" data-key="' + s.key + '" value="' + esc(v) + '"' + (s.min != null ? ' min="' + s.min + '"' : "") + (s.max != null ? ' max="' + s.max + '"' : "") + ' step="' + (s.type === "float" ? "0.01" : "1") + '">' + (s.unit ? '<span class="ad-unit">' + esc(s.unit) + "</span>" : "");
    else if (s.type === "times") inp = '<input class="ad-in" type="text" id="' + id + '" data-key="' + s.key + '" value="' + esc(Array.isArray(v) ? v.join(", ") : v) + '" placeholder="08:00, 16:30">';
    else if (s.type === "select") inp = '<select class="ad-in" id="' + id + '" data-key="' + s.key + '">' + s.options.map(function (o) { return '<option value="' + esc(o) + '"' + (o === v ? " selected" : "") + ">" + esc((s.labels && s.labels[o]) || o) + "</option>"; }).join("") + "</select>";
    else if (s.type === "tabs") inp = '<span class="ad-tabs">' + s.options.map(function (o) { return '<label><input type="checkbox" data-key="' + s.key + '" data-sub="' + o[0] + '"' + (v && v[o[0]] ? " checked" : "") + "> " + esc(o[1]) + "</label>"; }).join("") + "</span>";
    var range = (s.type === "int" || s.type === "float") && s.min != null ? '<small class="ad-range">' + s.min + "~" + s.max + "</small>" : "";
    var dflt = JSON.stringify(s["default"]) !== JSON.stringify(v) ? '<button class="ad-reset" data-reset="' + s.key + '" title="기본값으로: ' + esc(Array.isArray(s["default"]) ? s["default"].join(", ") : typeof s["default"] === "object" ? "모두 보이기" : s["default"]) + '">기본값</button>' : "";
    return '<div class="ad-row' + (s.key in draft ? " dirty" : "") + (fieldErr[s.key] ? " err" : "") + '"><div class="ad-lab"><label for="' + id + '">' + esc(s.label) + "</label>" + (s.help ? "<small>" + esc(s.help) + "</small>" : "") +
      (fieldErr[s.key] ? '<small class="ad-bad">' + esc(fieldErr[s.key]) + "</small>" : "") + '</div><div class="ad-ctl">' + inp + range + dflt + "</div></div>";
  }
  function settingsPanel() {
    if (!S) return "";
    var groups = [], by = {};
    S.schema.forEach(function (s) { if (!by[s.group]) { by[s.group] = []; groups.push(s.group); } by[s.group].push(s); });
    var n = Object.keys(draft).length;
    return '<section class="ad-card ad-wide" id="ad-set"><h3>설정 <small>settings.json</small><span class="ad-sp"></span>' +
      (n ? '<span class="ad-dirty">바뀐 항목 ' + n + "개</span>" : "") +
      '<button class="ad-btn ghost" data-ad="revert"' + (n ? "" : " disabled") + '>되돌리기</button><button class="ad-btn primary" data-ad="save"' + (n && native && !busy.save ? "" : " disabled") + ">" + (busy.save ? "저장 중…" : "저장") + "</button></h3>" +
      groups.map(function (g) { return '<div class="ad-group"><h4>' + esc(g) + "</h4>" + by[g].map(field).join("") + "</div>"; }).join("") + "</section>";
  }
  function channelsPanel() {
    if (!S || !S.update.channels.length) return "";
    return '<section class="ad-card ad-wide"><h3>채널·블로그 수집 상태 <small>channels.md · blogs.md</small></h3><table class="ad-tbl"><tr><th></th><th>이름</th><th>종류</th><th>마지막 성공</th><th>새 글</th><th>연속 실패</th><th>오류</th></tr>' +
      S.update.channels.map(function (c) {
        return "<tr><td>" + dot(c.ok, c.fails < 3) + "</td><td>" + esc(c.name) + "</td><td>" + (c.kind === "blog" ? "블로그" : "유튜브") + "</td><td>" + when(c.last_ok_at) + "</td><td>" + (c.new || 0) + "</td><td>" + (c.fails || 0) +
          '</td><td class="ad-muted">' + esc(c.error || "") + "</td></tr>";
      }).join("") + "</table></section>";
  }
  function logsPanel() {
    if (!S) return "";
    var opts = (S.logs || []).map(function (l) { return '<option value="' + esc(l.name) + '"' + (l.name === logState.name ? " selected" : "") + ">" + esc(l.name) + " (" + size(l.size) + ")</option>"; }).join("");
    return '<section class="ad-card ad-wide" id="ad-logs"><h3>로그<span class="ad-sp"></span><select class="ad-in" id="ad-log-name">' + opts + '</select><select class="ad-in" id="ad-log-lines">' +
      [100, 200, 500, 1000].map(function (n) { return "<option" + (n === logState.lines ? " selected" : "") + ">" + n + "</option>"; }).join("") + '</select><button class="ad-btn" data-ad="logs">' + (busy.logs ? "읽는 중…" : "불러오기") + "</button></h3>" +
      (logState.text ? '<pre class="ad-pre" id="ad-log-pre">' + esc(logState.text) + "</pre>" : '<div class="ad-muted">로그를 골라 불러오세요. 수집은 fetch.log·schedule.log, 앱 버튼은 app-update.log, 시세는 market.log예요.</div>') + "</section>";
  }

  // 목록을 자동 새로고침하는 동안에도 입력 중인 주소와 미리보기를 유지한다.
  function subscriptions(root) {
    root.innerHTML = '<section class="ad-card ad-wide"><h3>구독 추가</h3>' +
      '<form id="sub-form"><input id="sub-url" class="ad-in" aria-label="구독 주소" required maxlength="500" placeholder="유튜브 @핸들 또는 네이버 블로그 주소">' +
      '<button class="ad-btn primary">미리보기</button></form><div id="sub-preview"></div>' +
      '<p class="ad-muted">다음 수집부터 반영돼요. 구독을 해제해도 저장된 요약은 남아요. 목록은 Git 관리 대상인 channels.md와 blogs.md에 저장돼요.</p>' +
      '<div id="sub-msg" role="status" aria-live="polite"></div></section><div id="sub-list"></div>';
    var msg = $("sub-msg"), url = $("sub-url"), preview = $("sub-preview"), list = $("sub-list");
    var items = [], candidate = null, waiting = false;

    function draw() {
      list.innerHTML = ["youtube", "blog"].map(function (k) {
        var rows = items.filter(function (x) { return x.kind === k; });
        var count = rows.filter(function (x) { return !x.paused; }).length;
        return card((k === "youtube" ? "유튜브" : "네이버 블로그") + " <small>구독 중 " + count + " · 일시정지 " + (rows.length - count) + "</small>",
          rows.map(function (x) {
            return '<div class="sub-row" data-index="' + items.indexOf(x) + '"><div>' + dot(!x.paused, x.paused) + '<strong>' + esc(x.name) +
              '</strong>' + (x.paused ? ' <small>일시정지</small>' : '') + (x.archive ? ' <small>보관 시작 ' + esc(x.archive) + '</small>' : '') +
              '<small class="sub-path">' + esc(decodeSafe(x.url)) + '</small></div><div class="ad-btns"><button class="ad-btn" data-sub-action="' +
              (x.paused ? "resume" : "pause") + '">' + (x.paused ? "다시 구독" : "일시정지") +
              '</button><button class="ad-btn ghost" data-sub-action="remove">구독 해제</button></div></div>';
          }).join("") || '<p class="ad-muted">아직 등록한 구독이 없어요.</p>', "ad-wide");
      }).join("");
    }
    function decodeSafe(s) { try { return decodeURI(s); } catch (e) { return s; } }
    function request(action, args) {
      if (waiting) return;
      waiting = true;
      root.querySelectorAll("button,input").forEach(function (el) { el.disabled = true; });
      msg.className = "ad-muted";
      msg.textContent = action === "preview" ? "최근 게시물을 확인하고 있어요…" : action === "list" ? "목록을 읽고 있어요…" : "저장 중…";
      call(Object.assign({ op: "subscriptions", action: action }, args), function (res) {
        if (!root.isConnected) return;
        waiting = false;
        root.querySelectorAll("button,input").forEach(function (el) { el.disabled = false; });
        msg.className = res.ok ? "ad-run" : "ad-bad";
        if (!res.ok) { msg.textContent = res.error || "구독 목록을 확인하지 못했어요."; return; }
        if (res.preview) {
          candidate = res.preview;
          preview.innerHTML = '<div class="sub-sample"><small>' + (candidate.kind === "blog" ? "네이버 블로그" : "유튜브") +
            ' · 최근 게시물</small><p>' + esc(candidate.latest) + '</p><form id="sub-add"><label for="sub-name">표시 이름</label>' +
            '<input class="ad-in" id="sub-name" maxlength="60" required value="' + esc(candidate.name) + '"><button class="ad-btn primary">구독 추가</button></form></div>';
          msg.textContent = ""; $("sub-name").focus(); return;
        }
        items = res.items;
        if (action === "add") { candidate = null; preview.innerHTML = ""; url.value = ""; }
        draw();
        msg.textContent = {list:"", add:"구독을 추가했어요.", pause:"일시정지했어요.", resume:"구독을 재개했어요.", remove:"구독을 해제했어요."}[action];
        if (action !== "list") { S = null; toast(msg.textContent); }
      }, 190000);
    }
    url.oninput = function () { candidate = null; preview.innerHTML = ""; msg.textContent = ""; };
    root.onsubmit = function (e) {
      e.preventDefault();
      if (e.target.id === "sub-form") request("preview", {url:url.value.trim()});
      else if (candidate) request("add", {name:$("sub-name").value.trim(), url:candidate.url, key:candidate.key});
    };
    list.onclick = function (e) {
      var button = e.target.closest("[data-sub-action]");
      if (!button) return;
      var action = button.dataset.subAction, row = button.closest("[data-index]");
      if (action === "remove" && !button.dataset.sure) {
        button.dataset.sure = "1"; button.textContent = "한 번 더 누르면 해제";
        setTimeout(function () { delete button.dataset.sure; button.textContent = "구독 해제"; }, 4000);
        return;
      }
      request(action, {item:items[+row.dataset.index]});
    };
    request("list");
  }

  function paint() {
    var main = $("main"); if (!main || !onTab()) return;
    var y = window.scrollY, v = view();
    var head = '<div class="ad-head"><h2>관리</h2><span class="ad-muted">' + (S ? "상태 " + when(S.now) : "") + (lastMsg ? ' · <span class="ad-bad">' + esc(lastMsg) + "</span>" : "") +
      '</span><span class="ad-sp"></span><button class="ad-btn" data-ad="status"' + (busy.status || !native ? " disabled" : "") + '><span class="spin"></span>↻ 상태 새로고침</button></div>' +
      '<div class="ad-views"><a href="#admin" class="' + (v === "main" ? "on" : "") + '">대시보드</a><a href="#admin/data" class="' + (v === "data" ? "on" : "") + '">데이터 관리</a><a href="#admin/subscriptions" class="' + (v === "subscriptions" ? "on" : "") + '">구독 관리</a></div>';
    if (native && v === "subscriptions") {
      if ($("ad-subscriptions")) {
        var refresh = main.querySelector('[data-ad="status"]');
        if (refresh) refresh.disabled = !!busy.status;
        return;
      }
      main.innerHTML = '<div id="ad">' + head + '<div id="ad-subscriptions"></div></div>';
      subscriptions($("ad-subscriptions"));
      return;
    }
    if (v === "data") {
      // 표를 그려 둔 채 상태만 새로 읽었으면 현황 카드만 바꾼다 (검색·필터·스크롤 유지)
      var dc = $("ad-dcards"), dt = $("ad-data");
      if (dc && dt && dt.firstChild) { dc.outerHTML = dataCards(); var hd = main.querySelector(".ad-head"); if (hd) hd.outerHTML = head.slice(0, head.indexOf('<div class="ad-views">')); return; }
      main.innerHTML = '<div id="ad">' + head + dataView() + "</div>";
      if (window.renderDataTable) window.renderDataTable($("ad-data"));
      window.scrollTo(0, y);
      return;
    }
    if (!native) {
      main.innerHTML = '<div id="ad">' + head + '<div class="ad-empty">관리 탭은 맥 앱(데일리 갤러리)에서 동작해요.<br>브라우저에서는 <code>settings.json</code>을 직접 고치거나 터미널에서 <code>python3 scripts/admin.py</code>로 상태를 볼 수 있어요.</div>' + manualPanel() + "</div>";
      return;
    }
    main.innerHTML = '<div id="ad">' + head + statusCards() + runPanel() + manualPanel() + settingsPanel() + channelsPanel() + logsPanel() + "</div>";
    window.scrollTo(0, y);
    var pre = $("ad-log-pre"); if (pre) pre.scrollTop = pre.scrollHeight;
  }

  // ---------------------------------------------------------------- 입력
  function readField(el) {
    var key = el.getAttribute("data-key"), s = S.schema.filter(function (x) { return x.key === key; })[0]; if (!s) return;
    var v;
    if (s.type === "bool") v = el.checked;
    else if (s.type === "int" || s.type === "float") v = el.value === "" ? null : Number(el.value);
    else if (s.type === "tabs") { v = JSON.parse(JSON.stringify(key in draft ? draft[key] : S.settings[key])); v[el.getAttribute("data-sub")] = el.checked; }
    else v = el.value;
    if (JSON.stringify(v) === JSON.stringify(S.settings[key]) || (s.type === "times" && String(v).replace(/\s/g, "") === S.settings[key].join(","))) delete draft[key];
    else draft[key] = v;
    delete fieldErr[key];
    var sp = $("ad-set"); if (sp) { var y = window.scrollY, foc = document.activeElement && document.activeElement.id; sp.outerHTML = settingsPanel(); window.scrollTo(0, y); if (foc && $(foc)) $(foc).focus(); }
  }
  function save() {
    if (busy.save || !Object.keys(draft).length) return;
    busy.save = true; paint();
    var values = {};
    Object.keys(draft).forEach(function (k) { values[k] = draft[k]; });
    call({ op: "save", values: values }, function (res) {
      busy.save = false;
      if (res.ok) {
        S = res.status; draft = {}; fieldErr = {};
        if (window.applyGallerySettings) window.applyGallerySettings(S.settings);
        if (res.schedule_changed && native) {
          window.webkit.messageHandlers.gallery.postMessage({ action: "schedule" });
          setTimeout(function () { loadStatus(true); }, 1500);
        }
        toast("저장했어요 · " + (res.changed || []).length + "개 바뀜" + (res.schedule_changed ? " · 자동 수집 예약을 다시 등록했어요" : ""));
      } else {
        fieldErr = res.field_errors || {};
        toast(esc(res.error || "저장하지 못했어요"));
      }
      paint();
    }, 30000);
  }
  document.addEventListener("change", function (e) {
    if (!onTab()) return;
    var t = e.target;
    if (t.closest && t.closest("#ad-set") && t.hasAttribute("data-key")) readField(t);
    if (t.id === "ad-log-name") logState.name = t.value;
    if (t.id === "ad-log-lines") logState.lines = +t.value;
  });
  document.addEventListener("keydown", function (e) {
    if (onTab() && e.key === "Enter" && e.target && e.target.closest && e.target.closest("#ad-set") && e.target.tagName === "INPUT") { readField(e.target); }
  });
  document.addEventListener("click", function (e) {
    if (!onTab()) return;
    var t = e.target;
    var rs = t.closest("[data-reset]");
    if (rs) { var k = rs.getAttribute("data-reset"), s = S.schema.filter(function (x) { return x.key === k; })[0]; if (JSON.stringify(s["default"]) === JSON.stringify(S.settings[k])) delete draft[k]; else draft[k] = s["default"]; paint(); return; }
    var a = t.closest("[data-ad]");
    if (a) {
      var w = a.getAttribute("data-ad");
      if (w === "status" && view() === "subscriptions") {
        var root = $("ad-subscriptions");
        if (root && !root.querySelector("input:disabled")) subscriptions(root);
      } else if (w === "status") loadStatus();
      else if (w === "save") save();
      else if (w === "revert") { draft = {}; fieldErr = {}; paint(); }
      else if (w === "manual-save" || w === "manual-open") {
        if (w === "manual-save") { busy.manual = true; manMsg = ""; paint(); }
        call({ op: "manual", how: w === "manual-save" ? "save" : "open" }, function (res) {
          busy.manual = false;
          manMsg = res.ok ? esc(res.message) + (res.path ? " · <code>" + esc(res.path.replace(/^\/Users\/[^/]+/, "~")) + "</code>" : "") : '<span class="ad-bad">' + esc(res.error || "실패했어요") + "</span>";
          paint();
        });
      }
      else if (w === "logs") {
        var nm = $("ad-log-name"); logState.name = nm ? nm.value : logState.name; busy.logs = true; paint();
        call({ op: "logs", name: logState.name, lines: logState.lines }, function (res) { busy.logs = false; logState.text = res.ok ? res.text || "(비어 있어요)" : (res.error || "못 읽었어요"); paint(); });
      }
      return;
    }
    var r = t.closest("[data-ad-run]");
    if (r && !r.disabled) {
      var what = r.getAttribute("data-ad-run");
      if (r.getAttribute("data-kind") === "update") {
        upd = { busy: true, target: what, automatic: false, text: "시작하는 중…" }; paintRun();
        window.webkit.messageHandlers.gallery.postMessage({ action: "update", target: what });
        return;
      }
      busy["run:" + what] = true; paintRun();
      call({ op: "run", what: what }, function (res) {
        busy["run:" + what] = false;
        if (res.status) S = res.status;
        if (what === "kis-check") kisOut = res.output || res.error || "";
        toast(esc(res.ok ? res.message || "끝났어요" : res.error || "실패했어요"));
        paint();
      }, 180000);
    }
  });

  window.renderAdmin = function () {
    hookUpdateState();
    var dt = $("ad-data"); if (dt && view() === "data") dt.innerHTML = "";  // 탭을 다시 열면 표도 새로 그림
    paint();
    if (view() !== "subscriptions" && native && (!S || Date.now() - Date.parse(S.now) > 15000)) loadStatus(true);
  };
  // 관리 탭을 보는 동안 30초마다 상태만 새로 읽기 (설정을 고치는 중이면 건너뜀)
  setInterval(function () { if (onTab() && view() !== "subscriptions" && native && document.visibilityState !== "hidden" && !Object.keys(draft).length && !busy.save &&
      !(document.activeElement && document.activeElement.closest && document.activeElement.closest("#ad-set, #ad-logs"))) loadStatus(true); }, 30000);
})();
