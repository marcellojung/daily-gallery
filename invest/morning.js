/* 투자 탭 종합 '내 종목 브리핑' — 아침에 관심종목에 새로 생긴 일 (scripts/morning.py). 오늘 만든 것만 온다.
 * MorningView.panel(자료, 칸) · 다시 만들기는 앱에서만 (admin op "morning") */
(function () {
  "use strict";
  var KIT = window.InvestKit, esc = KIT.esc, busy = false;
  var KIND = { sig: "신호", alert: "알림가", disc: "공시", video: "요약", more: "" };
  function md(d) { return d ? +d.slice(4, 6) + "/" + +d.slice(6, 8) : ""; }
  function clock(t) { var h = +t.slice(11, 13); return (h < 12 ? "오전 " : "오후 ") + (h % 12 || 12) + ":" + t.slice(14, 16); }
  function note(n) {
    var t = esc(n.t);
    if (n.k === "video") t = '<a href="#yt/' + esc(n.id) + '">' + t + "</a> <small>" + esc(n.from || "") + "</small>";
    if (n.k === "disc") t = '<a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + esc(n.no) + '" target="_blank" rel="noopener">' + t + " ↗</a>";
    return '<li class="' + n.k + '">' + (KIND[n.k] ? "<i>" + KIND[n.k] + "</i>" : "") + "<span>" + t + "</span></li>";
  }
  function panel(b, c) {
    if (!b) return "";
    var body = b.rows.length ? '<div class="mo-g">' + b.rows.map(function (r) {
      return '<div class="mo-c" data-sym="' + esc(r.s) + '"><div class="mo-h"><b>' + esc(r.n) + '</b><span class="' + (r.big ? "big " : "") + KIT.cls(r.chp) + '">' + KIT.pct(r.chp) + "</span>" +
        "<small>" + (r.d && (r.mk === "kr" || r.mk === "us") ? md(r.d) + " 종가" : "지금") + (r.flow ? " · " + esc(r.flow) : "") + "</small></div>" +
        (r.notes.length ? "<ul>" + r.notes.map(note).join("") + "</ul>" : "") + "</div>";
    }).join("") + "</div>" : '<div class="empty-s">밤사이 눈에 띄는 일이 없었어요.</div>';
    var quiet = b.quiet.length ? '<div class="ivnote" style="padding:8px 10px 0">조용한 종목: ' + b.quiet.map(function (r) { return '<span class="mo-q" data-sym="' + esc(r.s) + '">' + esc(r.n) + ' <b class="' + KIT.cls(r.chp) + '">' + KIT.pct(r.chp) + "</b></span>"; }).join(" · ") + "</div>" : "";
    return KIT.panel("MY", "내 종목 브리핑", body + quiet, { cls: c, np: true, ex: clock(b.at) + "에 정리" + (KIT.native ? ' <button class="al-t" data-mo-again' + (busy ? " disabled" : "") + ">" + (busy ? "만드는 중…" : "다시 만들기") + "</button>" : "") });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-mo-again]"); if (!b || busy) return;
    busy = true; KIT.render();
    window.AlertView.call({ op: "morning" }, function (res) {
      busy = false;
      if (res.ok && res.morning) window.MorningView.fresh = res.morning;
      KIT.toast(res.ok ? "브리핑을 다시 만들었어요" : esc(res.error || "만들지 못했어요"));
      KIT.render();
    });
  });
  function today() { var d = new Date(), z = function (n) { return (n < 10 ? "0" : "") + n; }; return d.getFullYear() + "-" + z(d.getMonth() + 1) + "-" + z(d.getDate()); }
  window.MorningView = {
    fresh: null,  // 방금 다시 만든 것 (다음 시세 갱신 전까지 쓴다)
    panel: function (b, c) {
      var f = window.MorningView.fresh;
      if (f && f.date === today() && (!b || f.at > b.at)) b = f;
      return panel(b && b.date === today() ? b : null, c);
    }
  };
})();
