/* 윈도우 앱에서 index.html 맨 앞에 끼워 넣는 파일 (windows/server.py).
 * 맥 앱은 window.webkit.messageHandlers.gallery로 앱을 부른다. 같은 이름을 만들어 두면 화면 코드는 그대로 쓸 수 있다.
 *   화면 → 앱: POST /app/msg  (답은 {cb: "onMarketData", args: [...]} — 맥 앱이 부르는 함수와 같음)
 *   앱 → 화면: GET /app/events (실행 상태, 새로고침, 아래 줄에 쓸 정보)
 */
(function () {
  "use strict";
  if (window.top !== window) return;
  function send(msg) {
    return fetch("/app/msg", { method: "POST", headers: { "Content-Type": "application/json", "X-Gallery": "1" }, body: JSON.stringify(msg) })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (r) { if (r.cb && typeof window[r.cb] === "function") window[r.cb].apply(null, r.args); return r; });
  }
  // 앱이 답하지 못하면 화면이 기다리는 함수에 실패를 알려 준다
  var CB = { market: "onMarketData", admin: "onAdminData", note: "onNoteSaved", leave: "onLeaveSaved" };
  window.webkit = { messageHandlers: { gallery: { postMessage: function (msg) {
    send(msg).catch(function () {
      var f = window[CB[msg.action]];
      if (f) f(msg.req, { ok: false, error: "앱과 연결이 끊겼어요 — 앱 창을 닫고 다시 열어 주세요" });
      else if (msg.action === "watch" && window.onWatchSaved) window.onWatchSaved(msg.id, false, !!msg.on);
      else if (msg.action === "like" && window.onLikeSaved) window.onLikeSaved(msg.id, false, !!msg.on);
    });
  } } } };
  window.GALLERY_APP = { files: true };

  // ---------------------------------------------------------------- 바깥 링크는 평소 쓰는 브라우저로
  function outside(url) { try { var u = new URL(url, location.href); return /^https?:$/.test(u.protocol) && u.origin !== location.origin ? u.href : ""; } catch (e) { return ""; } }
  function go(url) { send({ action: "app", what: "open", url: url }).catch(function () {}); }
  function onLink(e) {
    var a = e.target && e.target.closest && e.target.closest("a[href]"), url = a && outside(a.href);
    if (url && (e.button === 0 || e.button === 1)) { e.preventDefault(); go(url); }
  }
  document.addEventListener("click", onLink);
  document.addEventListener("auxclick", onLink);
  window.addEventListener("message", function (e) {  // 인포그래픽 안의 링크 (server.py가 끼워 넣은 글이 보냄)
    var frames = document.querySelectorAll("iframe");
    if (!e.data || typeof e.data.galleryLink !== "string") return;
    for (var i = 0; i < frames.length; i++) if (frames[i].contentWindow === e.source) { var u = outside(e.data.galleryLink); if (u) go(u); return; }
  });

  // ---------------------------------------------------------------- 아래 줄 (맥 앱의 상태 줄과 '더보기' 메뉴)
  var bar, info = {}, state = {};
  var CSS = ":host{all:initial}" +
    ".b{position:fixed;left:0;right:0;bottom:0;height:30px;z-index:45;display:flex;align-items:center;gap:14px;padding:0 12px;box-sizing:border-box;background:var(--panel);color:var(--muted);border-top:1px solid var(--line);font:12px/1 'Malgun Gothic','Segoe UI',sans-serif}" +
    ".t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.4;color:var(--ink)}.i{white-space:nowrap}" +
    ".i i{display:inline-block;width:7px;height:7px;border-radius:50%;background:#d9822b;margin-right:4px}.i.ok i{background:#2f9e63}" +
    "button{font:inherit;color:var(--ink);background:none;border:1px solid var(--line);border-radius:999px;padding:4px 10px;cursor:pointer;white-space:nowrap}button:hover{border-color:var(--accent);color:var(--accent)}button:disabled{opacity:.5;cursor:default}" +
    "button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}" +
    ".m{position:fixed;right:10px;bottom:36px;z-index:46;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:5px;box-shadow:0 8px 28px rgba(0,0,0,.18)}.m[hidden]{display:none}.m button{border:0;border-radius:7px;text-align:left;padding:8px 12px;font:13px/1.2 'Malgun Gothic','Segoe UI',sans-serif}.m button:hover{background:var(--accent-soft)}" +
    "@media(max-width:820px){.o{display:none}}";
  function el(tag, cls, text) { var x = document.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = text; return x; }
  function badge(ok, text, tip) { var s = el("span", "i o" + (ok ? " ok" : "")); s.appendChild(el("i")); s.appendChild(document.createTextNode(text)); s.title = tip || ""; return s; }
  function paint() {
    if (!bar) return;
    var menu = bar.querySelector(".m"), b = bar.querySelector(".b");
    b.textContent = "";
    b.appendChild(el("span", "t", state.text || "준비됨"));
    if (info.last) b.appendChild(el("span", "i o", info.last));
    b.appendChild(badge(info.schedule, info.schedule ? "자동 " + info.times : "자동 실행 꺼짐", "더보기에서 켜고 끌 수 있어요. 컴퓨터가 꺼져 있었다면 켠 뒤에 놓친 업데이트를 실행해요."));
    b.appendChild(badge(info.claude, info.claude ? "Claude Code 요약" : "Claude Code 없음", info.claude ? "새 영상을 바로 요약해요." : "설치하면 영상·글을 바로 요약해요. windows/README.md를 봐 주세요."));
    b.appendChild(badge(info.ytdlp, info.ytdlp ? "자막 사용" : "자막 도구 없음", info.ytdlp ? "자막으로 요약해요." : "PowerShell에서 winget install --id yt-dlp.yt-dlp 하면 자막으로 더 정확하게 요약해요."));
    var up = el("button", "", state.busy ? (state.automatic ? "자동 업데이트 중…" : "업데이트 중…") : "지금 업데이트"); up.disabled = !!state.busy;
    up.onclick = function () { send({ action: "update", target: "youtube" }).catch(function () {}); };
    var more = el("button", "", "더보기"); more.setAttribute("aria-haspopup", "true"); more.setAttribute("aria-expanded", String(!menu.hidden));
    more.onclick = function (e) { e.stopPropagation(); menu.hidden = !menu.hidden; paint(); if (!menu.hidden) menu.querySelector("button").focus(); };
    b.appendChild(up); b.appendChild(more);
    var auto = menu.querySelector("[data-auto]"); auto.textContent = info.schedule ? "자동 업데이트 끄기" : "자동 업데이트 켜기 (" + (info.times || "") + ")";
  }
  function mount() {
    var host = el("div"), root = host.attachShadow({ mode: "open" });
    root.appendChild(el("style", "", CSS));
    bar = el("div"); root.appendChild(bar);
    bar.appendChild(el("div", "b"));
    var menu = el("div", "m"); menu.hidden = true; bar.appendChild(menu);
    [["auto", ""], ["channels", "채널 목록 편집 (channels.md)"], ["folder", "갤러리 폴더 열기"], ["log", "업데이트 기록 보기"]].forEach(function (x) {
      var b = el("button", "", x[1]); if (x[0] === "auto") b.setAttribute("data-auto", "1");
      b.onclick = function () { menu.hidden = true; send({ action: "app", what: x[0], on: !info.schedule }).catch(function () {}); paint(); };
      menu.appendChild(b);
    });
    document.addEventListener("click", function (e) { if (!menu.hidden && e.target !== host) { menu.hidden = true; paint(); } });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !menu.hidden) { menu.hidden = true; paint(); } });
    document.body.appendChild(host);
    var s = el("style", "", "body{padding-bottom:30px}.fab{bottom:46px!important}.toast,.lv-toast{bottom:48px!important}");
    document.head.appendChild(s);
    paint();
  }

  // ---------------------------------------------------------------- 앱이 알려 주는 것
  var waiting = false;
  /** 자료가 바뀌면 페이지를 새로 연다. 창을 열어 두었거나 적는 중이면 끝날 때까지 미룬다 (index.html의 galleryHold) */
  function reload() {
    waiting = !!(window.galleryHold && window.galleryHold());
    if (waiting) setTimeout(reload, 1000); else location.reload();
  }
  function listen() {
    var es = new EventSource("/app/events");
    es.addEventListener("state", function (e) { state = JSON.parse(e.data); paint(); if (window.onUpdateState) window.onUpdateState(state); });
    es.addEventListener("info", function (e) { info = JSON.parse(e.data); paint(); });
    es.addEventListener("reload", function () { if (!waiting) reload(); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { mount(); listen(); });
  else { mount(); listen(); }
})();
