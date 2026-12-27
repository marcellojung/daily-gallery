/* 투자 탭 8번 '내 성과' — 뱅크샐러드 엑셀을 달마다 반영하고 목표와 비교
 * 요청: {action:"admin", payload:{op:"perf", sub:…}} → scripts/perf.py (시세 갱신을 기다리지 않는 줄)
 * 화면은 invest.js의 render()가 window.PerfView.html()을 불러 그리고, 그 뒤로는 여기서만 다시 그린다(입력 중인 칸이 지워지지 않게).
 */
(function () {
  "use strict";
  var KIT = window.InvestKit, esc = KIT.esc, cls = KIT.cls, pct = KIT.pct, panel = KIT.panel;
  var D = null, sel = "", busy = "", err = "", up = null, tried = 0, open = false, addOpen = false, cumMode = false;
  var hide = false; try { hide = localStorage.getItem("dailyGallery.perfHide") === "1"; } catch (e) {}

  // ---------------------------------------------------------------- 앱과 주고받기 (관리 탭과 같은 다리. 번호 80만 번대는 이 화면, 90만부터는 뉴스 스탠드)
  var N = 800000, pend = {}, prev = window.onAdminData;
  window.onAdminData = function (r, res) {
    if (!(r > 800000 && r < 900000)) { if (prev) prev(r, res); return; }
    var cb = pend[r]; delete pend[r]; if (cb) cb(res || { ok: false });
  };
  function call(sub, body, cb) {
    if (!KIT.native) { cb({ ok: false, error: "맥 앱에서만 볼 수 있어요" }); return; }
    var r = ++N, p = { op: "perf", sub: sub }; Object.keys(body || {}).forEach(function (k) { p[k] = body[k]; });
    pend[r] = cb;
    window.webkit.messageHandlers.gallery.postMessage({ action: "admin", req: r, payload: p });
    setTimeout(function () { if (pend[r]) { delete pend[r]; cb({ ok: false, error: "앱이 답하지 않아요. 잠시 뒤 다시 해 주세요" }); } }, 120000);
  }
  function got(res) { if (res && res.ok && res.months) { D = res; if (!sel) sel = D.months.length ? D.months[D.months.length - 1].ym : D.now; } }
  function act(sub, body, msg, then) {
    if (busy) return;
    busy = sub; paint();
    call(sub, body, function (res) {
      busy = ""; err = res.ok ? "" : res.error || "저장하지 못했어요";
      if (res.ok) { got(res); clean = true; if (msg) KIT.toast(msg); }
      if (then) then(res);
      paint();
    });
  }
  function load() {
    tried = Date.now();
    call("view", {}, function (res) {
      if (res.ok) { got(res); err = ""; } else err = res.error || "기록을 읽지 못했어요";
      paint();
      if (res.ok && D.months.length) call("bench", {}, function (r) { if (r.ok) { got(r); paint(); } });
    });
  }

  // ---------------------------------------------------------------- 숫자·날짜
  function won(v, sign) { if (v == null) return "—"; if (hide) return "•••"; return (sign && v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(Math.round(v)).toLocaleString("en-US"); }
  function short(v) {
    if (hide) return "•••";
    var a = Math.abs(v), s = v < 0 ? "−" : "";
    return a >= 1e8 ? s + (a / 1e8).toFixed(a >= 1e9 ? 1 : 2).replace(/\.?0+$/, "") + "억" : a >= 1e4 ? s + Math.round(a / 1e4).toLocaleString("en-US") + "만" : s + a;
  }
  function ml(ym, full) { return (full ? ym.slice(0, 4) + "년 " : "") + +ym.slice(5) + "월"; }
  function add(ym, n) { var k = +ym.slice(0, 4) * 12 + +ym.slice(5) - 1 + n; return Math.floor(k / 12) + "-" + ("0" + (k % 12 + 1)).slice(-2); }
  function month(ym) { return D && D.months.filter(function (m) { return m.ym === ym; })[0]; }
  function goal(ym) { return D && D.goals.filter(function (g) { return g.ym === ym; })[0]; }
  function earned(ym) { return D.earn.filter(function (e) { return e.ym <= ym; }).reduce(function (a, e) { return { r: a.r + e.realized, d: a.d + e.dividend, cum: e.cum }; }, { r: 0, d: 0, cum: 0 }); }
  function before(ym) { var i = D.months.map(function (m) { return m.ym; }).indexOf(ym); return i > 0 ? D.months[i - 1] : null; }
  function comma(v) { return v == null || v === "" ? "" : Number(v).toLocaleString("en-US"); }

  // ---------------------------------------------------------------- 그래프
  function chart(labels, sers, W, H, f, zero) {
    var K = KIT.K(), all = []; sers.forEach(function (s) { s.v.forEach(function (x) { if (x != null) all.push(x); }); });
    if (!all.length) return "";
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all); if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    var pad = (hi - lo) * .12 || Math.abs(hi) * .05 || 1; lo = lo >= 0 ? Math.max(0, lo - pad) : lo - pad; hi += pad;
    var L = 58, R = 14, T = 10, B = 24, n = labels.length;
    var X = function (i) { return n === 1 ? (L + W - R) / 2 : L + i / (n - 1) * (W - L - R); }, Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); }, g = "";
    for (var k = 0; k <= 4; k++) { var y = lo + (hi - lo) * k / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" stroke="' + K.grid + '"/><text x="' + (L - 8) + '" y="' + (Y(y) + 4).toFixed(1) + '" font-size="11" text-anchor="end" fill="' + K.mute + '">' + f(y) + "</text>"; }
    if (zero && lo < 0 && hi > 0) g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '" stroke="' + K.ref + '"/>';
    var step = Math.max(1, Math.ceil(n / 9));
    labels.forEach(function (t, i) { if ((n - 1 - i) % step === 0) g += '<text x="' + X(i).toFixed(1) + '" y="' + (H - 6) + '" font-size="11" text-anchor="middle" fill="' + K.mute + '">' + t + "</text>"; });
    sers.forEach(function (s) {
      var seg = [], out = []; s.v.forEach(function (v, i) { if (v == null) { if (seg.length) out.push(seg); seg = []; } else seg.push([X(i), Y(v)]); }); if (seg.length) out.push(seg);
      out.forEach(function (p) {
        if (s.fill && p.length > 1) g += '<path d="M' + p.map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join("L") + "L" + p[p.length - 1][0].toFixed(1) + "," + (H - B) + "L" + p[0][0].toFixed(1) + "," + (H - B) + 'Z" fill="' + s.c + '" opacity=".1"/>';
        if (p.length > 1) g += '<polyline fill="none" stroke="' + s.c + '" stroke-width="' + (s.w || 1.6) + '"' + (s.d ? ' stroke-dasharray="' + s.d + '"' : "") + ' points="' + p.map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join(" ") + '"/>';
        if (!s.d || p.length === 1) p.forEach(function (q) { g += '<circle cx="' + q[0].toFixed(1) + '" cy="' + q[1].toFixed(1) + '" r="' + (s.w ? 3 : 2.2) + '" fill="' + s.c + '"/>'; });
      });
    });
    return '<svg class="pf-ch" viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + "</svg>";
  }
  function legend(a) { return '<div class="pf-lg">' + a.map(function (s) { return "<span><i style=\"border-top:2px " + (s.d ? "dashed" : "solid") + " " + s.c + '"></i>' + esc(s.n) + (s.t ? ' <b class="num ' + (s.k || "") + '">' + s.t + "</b>" : "") + "</span>"; }).join("") + "</div>"; }

  // ---------------------------------------------------------------- 조각들
  function inp(id, label, val, opt) {
    opt = opt || {};
    return '<label class="pf-f' + (opt.wide ? " wide" : "") + '"><span>' + label + (opt.h ? "<small>" + opt.h + "</small>" : "") + '</span><input id="pf-' + id + '" value="' + esc(val == null ? "" : val) + '"' +
      (opt.type ? ' type="' + opt.type + '"' : "") + (opt.money ? ' data-pf-money inputmode="numeric"' : "") + ' placeholder="' + esc(opt.ph || "") + '" autocomplete="off" spellcheck="false">' + (opt.u ? "<em>" + opt.u + "</em>" : "") + "</label>";
  }
  function btn(act_, text, on, more) { return '<button class="pf-b' + (on ? " on" : "") + '" data-pf="' + act_ + '"' + (more || "") + (busy ? " disabled" : "") + ">" + text + "</button>"; }
  function card(name, val, unit, state, note, bar) {
    return '<div class="eco"><div class="eh"><b>' + name + '</b></div><div class="ev"><span class="num">' + val + "</span><small>" + (unit || "") + "</small></div>" +
      '<div class="es">' + (state || "&nbsp;") + "</div>" + (bar == null ? "" : '<div class="pf-bar"><i style="width:' + Math.max(0, Math.min(100, bar)).toFixed(1) + '%"></i></div>') + '<div class="en">' + (note || "&nbsp;") + "</div></div>";
  }

  function upPanel() {
    var files = window.GALLERY_APP && window.GALLERY_APP.files, b = "";
    if (!up || !up.rows) {
      b = '<div class="pf-drop" id="pf-drop"><b>뱅크샐러드 엑셀을 여기에 끌어다 놓으세요</b><p>뱅크샐러드 앱 › 설정 › 데이터 내보내기 › 파일로 받기. 메일로 온 .xlsx나 .zip 그대로 넣어도 돼요.</p>' +
        '<div class="pf-row">' + inp("pw", "파일 비밀번호", "", { type: "password", ph: "걸려 있을 때만", h: "저장하지 않아요" }) +
        (files ? btn("pick", "파일 고르기", true) : "") + btn("scan", "폴더에서 읽기") + '<input type="file" id="pf-file" accept=".xlsx,.zip" hidden></div>' +
        '<p class="mt">' + (up && up.file ? "고른 파일: <b>" + esc(up.file) + "</b> · " : "") + "'투자현황' 표만 읽고 가계부 내역은 열지 않아요 · 폴더는 <code>data/banksalad</code>" + (files ? "" : " · 파일 고르기 버튼은 <code>앱 만들기.command</code>로 앱을 새로 만들면 생겨요") + "</p></div>";
      return panel("XLS", "엑셀 올리기", b, { cls: "c12", ex: D && D.months.length ? '<button class="pf-x" data-pf="close">닫기</button>' : "" });
    }
    var br = {}, on = function (x) { return up.skip.indexOf(x) < 0; };
    up.rows.forEach(function (r) { var o = br[r.broker] = br[r.broker] || { n: 0, v: 0 }; o.n++; o.v += r.value; });
    var rows = up.rows.filter(function (r) { return on(r.broker); }), tot = rows.reduce(function (a, r) { return a + r.value; }, 0);
    var ST = { added: "새로 추가", changed: "값 바뀜", same: "그대로" }, c = { added: 0, changed: 0, same: 0 }; rows.forEach(function (r) { c[r.st]++; });
    b = '<div class="pf-row">' + inp("upym", "반영할 달", up.ym, { type: "month", ph: "2026-12" }) + '<div class="pf-chk"><span>금융사</span>' + Object.keys(br).map(function (k) {
      return '<label><input type="checkbox" data-pf-br="' + esc(k) + '"' + (on(k) ? " checked" : "") + "> " + esc(k) + " <small>" + br[k].n + "개 · " + short(br[k].v) + "</small></label>"; }).join("") + "</div></div>" +
      '<p class="pf-sum">' + (up.moved ? "달을 바꿔서, 반영할 때 그 달의 기록과 다시 비교해요 · " : "새로 추가 <b>" + c.added + "</b> · 값 바뀜 <b>" + c.changed + "</b> · 그대로 <b>" + c.same + "</b>" + (up.gone.length ? " · 파일에 없어 지울 것 <b>" + up.gone.length + "</b>" : "") + " · ") + "합계 <b>" + won(tot) + "원</b></p>" +
      '<div class="pf-scr"><table class="q"><tr><th>상품</th><th>금융사</th><th>원금</th><th>평가금액</th><th>수익률</th><th></th></tr>' + rows.map(function (r) {
        var p = r.principal ? (r.value / r.principal - 1) * 100 : null;
        return '<tr><td class="nmc">' + esc(r.name) + "</td><td>" + esc(r.broker) + '</td><td class="num">' + won(r.principal) + '</td><td class="num n">' + won(r.value) + '</td><td class="num ' + cls(p) + '">' + pct(p) + "</td><td><small>" + (up.moved ? "" : ST[r.st] + (r.was != null ? " (전 " + won(r.was) + ")" : "")) + "</small></td></tr>"; }).join("") +
      (up.moved ? "" : up.gone.map(function (r) { return '<tr class="stale"><td class="nmc">' + esc(r.name) + "</td><td>" + esc(r.broker) + '</td><td></td><td class="num">' + won(r.value) + "</td><td></td><td><small>지움</small></td></tr>"; }).join("")) + "</table></div>" +
      '<div class="pf-row end">' + btn("up-cancel", "취소") + btn("up-apply", busy === "apply" ? "반영하는 중…" : "이대로 반영", true) + "</div>";
    return panel("XLS", "엑셀 확인 — " + esc(up.file), b, { cls: "c12", ex: esc(up.date) + " 기준" });
  }

  function earnCard() {
    var e = earned(sel);
    return card("지금까지 번 돈", won(e.cum, 1), "원", "실현 " + won(e.r, 1) + " · 배당 " + won(e.d), D.earn.length ? "실현손익 + 배당 · " + ml(sel, 1) + "까지" : "아래에서 실현손익과 배당을 적으면 더해져요");
  }
  function cards() {
    var m = month(sel), g = goal(sel), ds = "";
    if (!m) return '<div class="ecos pf-cards">' + earnCard() + '</div><div class="empty-s">' + ml(sel, 1) + "은 엑셀 기록이 없어요. 실현손익과 배당은 엑셀 없이도 아래에서 적을 수 있어요.</div>";
    var r = m.principal ? m.unreal / m.principal * 100 : null, a = g && g.value ? m.value / g.value * 100 : null, end = D.goals[D.goals.length - 1];
    ds += card("평가금액", won(m.value), "원", m.profit == null ? "첫 기록이에요" : "지난 기록보다 " + won(m.value - before(sel).value, 1) + "원", (m.date ? esc(m.date.slice(5).replace("-", "/")) + " 기준 · " : "") + "원금 " + won(m.principal) + "원");
    ds += card("평가손익", won(m.unreal, 1), "원", '<span class="' + cls(r) + '">' + pct(r) + "</span>", "아직 팔지 않은 상품의 이익이에요");
    ds += card("이 달 손익", m.profit == null ? "—" : won(m.profit, 1), m.profit == null ? "" : "원", m.ret == null ? "다음 달부터 계산해요" : '<span class="' + cls(m.ret) + '">' + pct(m.ret) + "</span>" + (m.ksm != null ? "<small>코스피 " + pct(m.ksm) + "</small>" : ""),
      m.profit == null ? "" : (m.gap ? m.gap + 1 + "달 치 · " : "") + "평가손익 변화 포함 · 실현 " + won(m.realized, 1) + " · 배당 " + won(m.dividend) + " · 더 넣은 돈 " + won(m.net, 1));
    ds += earnCard();
    ds += g ? card("이 달 목표", a.toFixed(1), "%", m.value >= g.value ? "✓ 목표를 넘었어요" : won(g.value - m.value) + "원 남았어요", "목표 " + won(g.value) + "원" + (end && end.ym !== sel ? " · 마지막 목표 " + ml(end.ym, 1) + " " + short(end.value) : ""), a)
      : card("이 달 목표", "—", "", "아직 목표가 없어요", "아래 '목표 만들기'에서 정해 주세요");
    return '<div class="ecos pf-cards">' + ds + "</div>";
  }

  // 달마다 번 돈(실현손익 + 배당) 막대. 최근 12달, 그 전 기록이 있으면 24달까지. 막대를 누르면 그 달로
  function earnPanel() {
    if (!D.earn.length) return panel("ERN", "월별 번 돈", '<div class="empty-s">아직 적은 실현손익·배당이 없어요. 위의 ‹ › 로 달을 고르고 아래 기록 칸에 적으면 달마다 막대로 보여 드려요.</div>', { cls: "c12" });
    var K = KIT.K(), C = [K.cmp[1], K.cmp[3]], a = add(D.now, -11), xs = [], by = {};
    if (D.earn[0].ym < a) a = D.earn[0].ym < add(D.now, -23) ? add(D.now, -23) : D.earn[0].ym;
    for (var y = a; y <= D.now; y = add(y, 1)) xs.push(y);
    D.earn.forEach(function (e) { by[e.ym] = e; });
    var up_ = 0, dn_ = 0; xs.forEach(function (x) { var e = by[x]; if (e) { up_ = Math.max(up_, Math.max(e.realized, 0) + Math.max(e.dividend, 0)); dn_ = Math.min(dn_, Math.min(e.realized, 0) + Math.min(e.dividend, 0)); } });
    var raw = (up_ - dn_) / 4 || 1, p10 = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), st = [1, 2, 5, 10].filter(function (k) { return k * p10 >= raw * .999; })[0] * p10;
    var hi = Math.ceil(up_ / st) * st, lo = Math.floor(dn_ / st) * st; if (hi === lo) hi = lo + st;
    var W = 1240, H = 250, L = 66, R = 14, T = 20, B = lo < 0 ? 40 : 26, sl = (W - L - R) / xs.length, w = Math.min(24, sl * .6), Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); }, g = "";
    for (var k = 0; k <= Math.round((hi - lo) / st); k++) { var t = lo + st * k, ty = Y(t).toFixed(1); g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + ty + '" y2="' + ty + '" stroke="' + (Math.abs(t) < st / 2 ? K.ref : K.grid) + '"/><text x="' + (L - 8) + '" y="' + (+ty + 4) + '" font-size="12" text-anchor="end" fill="' + K.mute + '">' + short(t) + "</text>"; }
    // 0에서 먼 쪽 끝만 둥글게, 두 칸이 맞닿으면 2px 띄움
    var bar = function (x, v0, v1, c, end) {
      var y0 = Y(v0), y1 = Y(v1), s = y1 < y0 ? -1 : 1; if (v0) y0 += s * 2;
      if ((y1 - y0) * s < 1) y1 = y0 + s;
      var r = end ? Math.min(4, Math.abs(y1 - y0)) : 0, f = function (n) { return n.toFixed(1); };
      return '<path fill="' + c + '" d="M' + f(x) + "," + f(y0) + "V" + f(y1 - s * r) + "Q" + f(x) + "," + f(y1) + " " + f(x + r) + "," + f(y1) + "H" + f(x + w - r) + "Q" + f(x + w) + "," + f(y1) + " " + f(x + w) + "," + f(y1 - s * r) + "V" + f(y0) + 'Z"/>';
    };
    xs.forEach(function (x, i) {
      var e = by[x], cx = L + sl * (i + .5), b = "", tip = ml(x, 1) + (e ? " · 번 돈 " + won(e.sum, 1) + "원 (실현 " + won(e.realized, 1) + " · 배당 " + won(e.dividend) + ") · 여기까지 " + won(e.cum, 1) + "원" : " · 적은 기록이 없어요");
      if (e) {
        var same = e.realized && e.dividend && (e.realized > 0) === (e.dividend > 0);
        if (e.realized) b += bar(cx - w / 2, 0, e.realized, C[0], !same);
        if (e.dividend) b += bar(cx - w / 2, same ? e.realized : 0, same ? e.sum : e.dividend, C[1], true);
        if (xs.length <= 12 || x === sel) { var top = Math.max(e.realized, 0) + Math.max(e.dividend, 0); b += '<text x="' + cx.toFixed(1) + '" y="' + (top ? Y(top) - 6 : Y(e.sum) + 15).toFixed(1) + '" font-size="12" text-anchor="middle" fill="' + K.soft + '">' + short(e.sum) + "</text>"; }
      }
      g += '<g class="pf-eb" data-pf-ym="' + x + '"><title>' + esc(tip) + '</title><rect class="hit' + (x === sel ? " on" : "") + '" x="' + (L + sl * i).toFixed(1) + '" y="' + T + '" width="' + sl.toFixed(1) + '" height="' + (H - T) + '"/>' + b +
        '<text x="' + cx.toFixed(1) + '" y="' + (H - 7) + '" font-size="12" text-anchor="middle" fill="' + (x === sel ? K.ink : K.mute) + '">' + (+x.slice(5) === 1 || !i ? "'" + x.slice(2, 4) + "." + +x.slice(5) : +x.slice(5) + "월") + "</text></g>";
    });
    var s = xs.reduce(function (o, x) { var e = by[x]; return e ? { r: o.r + e.realized, d: o.d + e.dividend } : o; }, { r: 0, d: 0 });
    var lg = '<div class="pf-lg">' + [["실현손익", C[0], s.r], ["배당", C[1], s.d]].map(function (q) { return '<span><i class="sq" style="background:' + q[1] + '"></i>' + q[0] + ' <b class="num">' + won(q[2], 1) + "원</b></span>"; }).join("") + '<span>합계 <b class="num">' + won(s.r + s.d, 1) + "원</b></span></div>";
    return panel("ERN", "월별 번 돈", lg + '<svg class="pf-ch" viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + "</svg>", { cls: "c12", ex: "최근 " + xs.length + "달 · 실현손익 + 배당 · 막대를 누르면 그 달로 바뀌어요" });
  }

  function charts() {
    var K = KIT.K(), a = D.months[0].ym, last = D.months[D.months.length - 1].ym, end = add(last, D.goals.length ? 3 : 0), ge = D.goals.length ? D.goals[D.goals.length - 1].ym : last, xs = [], y = a;
    if (end > ge) end = ge > last ? ge : last;
    while (y <= end && xs.length < 121) { xs.push(y); y = add(y, 1); }
    var pick = function (k) { return xs.map(function (x) { var m = month(x); return m ? m[k] : null; }); }, lb = xs.map(function (x) { return +x.slice(5) === 1 ? "'" + x.slice(2, 4) + ".1" : +x.slice(5) + "월"; });
    var join = function (v) { var p = null, o = v.slice(); for (var i = 0; i < o.length; i++) { if (o[i] != null) { if (p != null && i - p > 1) for (var j = p + 1; j < i; j++) o[j] = o[p] + (o[i] - o[p]) * (j - p) / (i - p); p = i; } } return o; };
    var s1 = [{ n: "평가금액", v: join(pick("value")), c: K.up, w: 2.2, fill: 1 }, { n: "원금", v: join(pick("principal")), c: K.mute, d: "2 3" }];
    if (D.goals.length) s1.push({ n: "목표", v: xs.map(function (x) { var g = goal(x); return g ? g.value : null; }), c: K.hi, d: "6 4" });
    var L = D.months[D.months.length - 1], x2 = xs.filter(function (x) { return x <= last; }), n2 = x2.length;
    var cut = function (k) { return join(pick(k)).slice(0, n2); };
    var s2 = [{ n: "내 수익률", v: cut("twr"), c: K.up, w: 2.2, t: pct(L.twr), k: cls(L.twr) }];
    if (L.ks != null) s2.push({ n: "코스피", v: cut("ks"), c: K.cmp[1], t: pct(L.ks), k: cls(L.ks) });
    if (L.sp != null) s2.push({ n: "S&P500", v: cut("sp"), c: K.cmp[2], t: pct(L.sp), k: cls(L.sp) });
    return panel("AST", "평가금액과 목표", legend(s1) + chart(lb, s1, 720, 260, short), { cls: "c7" }) +
      panel("RET", "수익률 비교", legend(s2) + (n2 < 2 ? '<div class="empty-s">두 달째 기록부터 코스피·S&P500과 비교해 드려요</div>' : chart(lb.slice(0, n2), s2, 500, 260, function (v) { return (v < -.05 ? "−" : "") + Math.abs(v).toFixed(1) + "%"; }, 1)) + (D.bench_err ? '<div class="ivnote">' + esc(D.bench_err) + "</div>" : ""), { cls: "c5", ex: ml(a, 1) + " = 0%" });
  }

  function pendingIncome() {
    var dates = new Set(D.months.map(function (m) { return m.ym; }).concat(Object.keys(D.extra || {})));
    var rows = Array.from(dates).sort().reverse().map(function (ym) {
      var x = D.extra[ym] || {}, missing = [];
      if (x.realized == null) missing.push("실현손익");
      if (x.dividend == null) missing.push("배당");
      if (ym > D.now || !missing.length) return "";
      return '<button class="pf-b" data-pf-review="' + esc(ym) + '">' + ml(ym, 1) + ' · ' + missing.join("·") + '</button>';
    }).filter(Boolean);
    if (!rows.length) return "";
    return '<details class="pf-review"><summary>입력 확인이 필요한 달 ' + rows.length + '개 · 미확인 금액은 0원으로 임시 계산해요</summary>' +
      '<div class="pf-row">' + rows.join("") + '</div></details>';
  }

  function forms() {
    var x = (D.extra || {})[sel] || {}, g = goal(sel), p = D.plan || {}, m = month(sel) || D.months[D.months.length - 1];
    var f1 = '<div class="pf-form">' + inp("goal", "이 달 목표 평가금액", g ? comma(g.value) : "", { money: 1, u: "원", h: g ? (g.src === "auto" ? "자동으로 만든 값" : "직접 고친 값") : "" }) +
      inp("real", "실현손익", comma(x.realized), { money: 1, u: "원", ph: "팔아서 번 돈 (손실은 −)", h: "세금·수수료 뺀 값" }) + inp("div", "배당", comma(x.dividend), { money: 1, u: "원", ph: "받은 배당" }) +
      inp("memo", "메모", x.memo || "", { wide: 1, ph: "이 달의 매매 이유, 배운 점" }) + '<div class="pf-row end">' + btn("month", busy === "month" ? "저장하는 중…" : ml(sel) + " 저장", true) + "</div></div>" +
      '<div class="ivnote">실현손익과 배당은 엑셀에 없어요. 금액이 없음을 확인했다면 0을 적고, 아직 모르면 비워 두세요. 예전 기록의 0원은 다시 확인해 주세요.</div>';
    var f2 = '<div class="pf-form">' + inp("gfrom", "시작 달", p.from || (m ? m.ym : D.now), { type: "month", ph: "2026-12" }) + inp("gto", "목표 달", p.to || add(D.now, 12), { type: "month", ph: "2027-12" }) +
      inp("gstart", "시작 금액", comma(p.start != null ? p.start : m ? m.value : ""), { money: 1, u: "원" }) + inp("gdep", "매달 넣을 돈", comma(p.deposit != null ? p.deposit : ""), { money: 1, u: "원", ph: "예: 500,000" }) +
      inp("grate", "기대 연 수익률", p.rate != null ? p.rate : "", { u: "%", ph: "예: 7" }) + '<div class="pf-row end">' + (D.goals.length ? btn("goals-clear", "목표 지우기") : "") + btn("goals", D.goals.length ? "다시 만들기" : "달마다 목표 만들기", true) + "</div></div>" +
      '<div class="ivnote">시작 금액에 매달 넣을 돈과 수익률을 더해 달마다 목표를 만들어요. 직접 고친 달은 다시 만들어도 그대로예요.</div>';
    return panel("REC", ml(sel, 1) + " 기록", f1, { cls: "c6" }) + panel("GOAL", "목표 만들기", f2, { cls: "c6" });
  }

  function table() {
    var ys = {}, list; D.months.forEach(function (m) { ys[m.ym] = 1; }); D.goals.forEach(function (g) { if (g.ym <= add(D.now, 2)) ys[g.ym] = 1; }); D.earn.forEach(function (e) { ys[e.ym] = 1; });
    Object.keys(D.extra || {}).forEach(function (y) { ys[y] = 1; });
    list = Object.keys(ys).sort().reverse();
    return panel("MON", "월별 기록", '<div class="pf-scr"><table class="q pf-m"><tr><th>달</th><th>평가금액</th><th>목표</th><th>달성률</th><th>원금</th><th>실현손익</th><th>배당</th><th>이 달 손익</th><th>수익률</th><th>코스피</th><th>S&P500</th><th class="l">메모</th></tr>' + list.map(function (y) {
      var m = month(y), g = goal(y), x = (D.extra || {})[y] || {}, a = m && g && g.value ? m.value / g.value * 100 : null, c = function (v) { return '<td class="num ' + (v == null ? "" : cls(v)) + '">' + pct(v) + "</td>"; };
      return '<tr data-pf-ym="' + y + '" class="' + (y === sel ? "on" : "") + (m ? "" : " stale") + '"><td>' + ml(y, 1) + "</td><td class=\"num n\">" + (m ? won(m.value) : "—") + '</td><td class="num">' + (g ? won(g.value) + (g.src === "manual" ? "<small>직접</small>" : "") : "—") +
        '</td><td class="num">' + (a == null ? "—" : a.toFixed(0) + "%" + (a >= 100 ? " ✓" : "")) + '</td><td class="num">' + (m ? won(m.principal) : "—") + '</td><td class="num">' + (x.realized != null ? won(x.realized, 1) : (m || D.extra[y] ? "미확인" : "—")) + '</td><td class="num">' + (x.dividend != null ? won(x.dividend) : (m || D.extra[y] ? "미확인" : "—")) +
        '</td><td class="num ' + (m && m.profit != null ? cls(m.profit) : "") + '">' + (m && m.profit != null ? won(m.profit, 1) : "—") + "</td>" + c(m ? m.ret : null) + c(m ? m.ksm : null) + c(m ? m.spm : null) + '<td class="l memo" title="' + esc(x.memo || "") + '">' + esc(x.memo || "") + "</td></tr>";
    }).join("") + "</table></div>", { cls: "c12", ex: "달을 누르면 위 내용이 그 달로 바뀌어요" });
  }

  function holds() {
    var hs = D.holds.filter(function (h) { return h.ym === sel; }), b4 = before(sel), old = {}, br = {}, tot = 0;
    if (b4) D.holds.forEach(function (h) { if (h.ym === b4.ym) old[h.broker + "|" + h.name] = h; });
    hs.forEach(function (h) { var o = br[h.broker] = br[h.broker] || { p: 0, v: 0 }; o.p += h.principal; o.v += h.value; tot += h.value; });
    var ov = {}; if (b4) D.holds.forEach(function (h) { if (h.ym === b4.ym) ov[h.broker] = (ov[h.broker] || 0) + h.value; });
    var t = hs.length ? '<div class="pf-scr"><table class="q"><tr><th>상품</th><th>금융사</th><th>비중</th><th>원금</th><th>평가금액</th><th>평가손익</th><th>수익률</th><th>지난 기록보다</th><th></th></tr>' + hs.map(function (h) {
      var p = h.principal ? (h.value / h.principal - 1) * 100 : null, o = old[h.broker + "|" + h.name];
      return '<tr><td class="nmc">' + esc(h.name) + "<small>" + esc(h.kind) + "</small></td><td>" + esc(h.broker) + '</td><td class="num">' + (tot ? (h.value / tot * 100).toFixed(1) + "%" : "—") + '</td><td class="num">' + won(h.principal) + '</td><td class="num n">' + won(h.value) + '</td><td class="num ' + cls(h.value - h.principal) + '">' + won(h.value - h.principal, 1) +
        '</td><td class="num ' + cls(p) + '">' + pct(p) + '</td><td class="num">' + (!b4 ? "—" : o ? won(h.value - o.value, 1) : "<small>새로 삼</small>") + '</td><td class="x"><button class="pf-x" data-pf-del="' + esc(h.broker) + "|" + esc(h.name) + '" title="이 달 기록에서 빼기">✕</button></td></tr>';
    }).join("") + "</table></div>" : '<div class="empty-s">' + ml(sel, 1) + "에 기록한 상품이 없어요</div>";
    if (addOpen) t += '<div class="pf-form add">' + inp("hb", "금융사", "", { ph: "예: 키움증권" }) + inp("hn", "상품", "", { ph: "예: 예수금" }) + inp("hp", "원금", "", { money: 1, u: "원", ph: "비우면 평가금액과 같게" }) + inp("hv", "평가금액", "", { money: 1, u: "원" }) + '<div class="pf-row end">' + btn("hold", ml(sel) + "에 넣기", true) + "</div></div>";
    var bs = Object.keys(br).sort(function (a, b) { return br[b].v - br[a].v; }).map(function (k) {
      var o = br[k], r = o.p ? (o.v / o.p - 1) * 100 : null;
      return '<div class="pf-br"><div><b>' + esc(k) + '</b><span class="num">' + won(o.v) + "원</span></div><div class=\"pf-bar\"><i style=\"width:" + (tot > 0 ? o.v / tot * 100 : 0).toFixed(1) + '%"></i></div><div><small>' + (tot ? (o.v / tot * 100).toFixed(1) + "%" : "") + (ov[k] != null ? " · 지난 기록보다 " + won(o.v - ov[k], 1) : "") + '</small><small class="num ' + cls(r) + '">' + won(o.v - o.p, 1) + " (" + pct(r) + ")</small></div></div>";
    }).join("");
    var lg = D.logs.length ? '<h4 class="eco-g">엑셀 반영 기록</h4><div class="pf-log">' + D.logs.slice(0, 5).map(function (l) { return "<div><b>" + ml(l.ym, 1) + "</b><span>" + esc(l.at.slice(5, 16).replace("-", "/").replace("T", " ")) + "</span><small>추가 " + l.added + " · 바뀜 " + l.changed + " · 그대로 " + l.same + (l.removed ? " · 지움 " + l.removed : "") + "</small></div>"; }).join("") + "</div>" : "";
    return panel("HLD", ml(sel, 1) + " 보유 상품", t, { cls: "c8", ex: '<button class="pf-x" data-pf="add">' + (addOpen ? "닫기" : "＋ 직접 넣기") + "</button>" + (hs.length ? ' <button class="pf-x" data-pf="month-del">이 달 기록 지우기</button>' : "") }) +
      panel("BRK", "금융사별", (bs || '<div class="empty-s">기록이 없어요</div>') + lg, { cls: "c4" });
  }

  // 순자산·자산 비중(networth.js)에 넘겨주는 도구
  function ctx() { return { D: D, sel: sel, won: won, short: short, ml: ml, add: add, chart: chart, legend: legend, inp: inp, btn: btn, act: act, val: val, paint: paint, sure: confirm2 }; }

  function inner() {
    if (!KIT.native) return '<div class="pn"><div class="bd"><div class="empty-s" style="padding:50px 10px">내 성과는 맥 앱에서만 볼 수 있어요</div></div></div>';
    if (!D) return '<div class="pn"><div class="bd"><div class="empty-s" style="padding:50px 10px">' + (err ? esc(err) : "기록을 읽는 중…") + "</div></div></div>";
    var has = D.months.length > 0, w = err ? '<div class="re-warn">' + esc(err) + "</div>" : "";
    var top = '<div class="eco-top pf-top"><span class="seg"><button data-pf="prev" aria-label="앞 달">‹</button><button class="on">' + ml(sel, 1) + '</button><button data-pf="next" aria-label="다음 달"' + (sel >= D.now ? " disabled" : "") + ">›</button></span>" +
      '<div class="pf-row end">' + btn("hide", hide ? "금액 보이기" : "금액 가리기") + (has ? btn("open", "엑셀 올리기", true) : "") + "</div>" + w + "</div>";
    if (!has) return top + '<div class="grid">' + upPanel() + panel("HOW", "이렇게 써요", '<ol class="eco-rule"><li>한 달에 한 번 뱅크샐러드 엑셀을 올려요. 같은 달에 다시 올리면 값이 새로 고쳐져요.</li><li>판 이익(실현손익)과 배당을 적어요.</li><li>목표를 정하면 달마다 얼마나 왔는지, 코스피·S&P500보다 나은지 보여 줘요.</li></ol><div class="ivnote">기록은 이 맥의 <code>data/gallery.db</code>에만 저장돼요.</div>', { cls: "c12" }) + holds() + "</div>";
    return top + pendingIncome() + (open || up ? '<div class="grid pf-up">' + upPanel() + "</div>" : "") + cards() + '<div class="grid">' + earnPanel() + charts() + (window.NetWorthView ? window.NetWorthView.html(ctx()) : "") + forms() + table() + holds() + "</div>" +
      '<div class="foot">번 돈 = 실현손익 + 배당 · 이 달 손익 = 평가손익 변화 + 실현손익 + 배당 · 월 수익률 = 이 달 손익 ÷ (지난 평가금액 + 더 넣은 돈의 절반) · 증권사에 넣어 두고 투자하지 않은 예수금은 엑셀의 투자현황에 없으면 빠져요(직접 넣기로 더할 수 있어요) · 기록은 이 맥의 <code>data/gallery.db</code>에만 저장돼요</div>';
  }

  // ---------------------------------------------------------------- 다시 그리기: 고치던 칸은 그대로 (저장했거나 달을 바꿨을 때만 새 값으로)
  var clean = false;
  function paint() {
    var el = document.getElementById("iv-pf"); if (!el) return;
    var keep = {}, a = document.activeElement, fid = a && a.id && a.id.indexOf("pf-") === 0 ? a.id : "", pos = fid ? a.selectionStart : 0;
    if (!clean) el.querySelectorAll("input[id^=pf-]").forEach(function (x) { if (x.type !== "file" && x.value !== x.defaultValue) keep[x.id] = x.value; });
    clean = false;
    el.className = hide ? "hid" : ""; el.innerHTML = inner();
    Object.keys(keep).forEach(function (k) { var x = document.getElementById(k); if (x) x.value = keep[k]; });
    var f = fid && document.getElementById(fid); if (f) { f.focus(); try { f.setSelectionRange(pos, pos); } catch (e) {} }
  }
  function val(id) { var e = document.getElementById("pf-" + id); return e ? e.value.trim() : ""; }

  function parsed(res) {
    busy = "";
    if (!res.ok) { err = res.error || "파일을 읽지 못했어요"; if (up) up.rows = null; }
    else { err = ""; clean = true; up = { file: res.file, date: res.date, ym: res.ym, rows: res.rows, gone: res.gone, skip: res.skip || [], moved: false }; }
    paint();
  }
  function read(file) {
    if (busy) return;
    if (!/\.(xlsx|zip)$/i.test(file.name)) { err = "엑셀(.xlsx)이나 .zip 파일을 넣어 주세요"; paint(); return; }
    if (file.size > 25 * 1024 * 1024) { err = "파일이 너무 커요 (25MB까지)"; paint(); return; }
    var pw = val("pw"), fr = new FileReader();
    open = true; busy = "parse"; up = { file: file.name }; paint();
    fr.onload = function () { call("parse", { name: file.name, password: pw, data: String(fr.result).split(",")[1] || "" }, parsed); };
    fr.onerror = function () { parsed({ ok: false, error: "파일을 열지 못했어요" }); };
    fr.readAsDataURL(file);
  }
  function go(n) { var y = add(sel, n); if (y > D.now) return; sel = y; clean = true; paint(); }

  function here(e) { return e.target.closest && e.target.closest("#iv-pf"); }
  document.addEventListener("click", function (e) {
    if (!here(e) || !D) return;
    if (window.NetWorthView && window.NetWorthView.click(e, ctx())) return;
    var b = e.target.closest("[data-pf]"), k = b && b.getAttribute("data-pf"), x;
    if (k === "hide") { hide = !hide; try { localStorage.setItem("dailyGallery.perfHide", hide ? "1" : "0"); } catch (er) {} paint(); }
    else if (k === "open") { open = true; paint(); x = document.getElementById("pf-drop"); if (x) x.scrollIntoView({ block: "center" }); }
    else if (k === "close" || k === "up-cancel") { open = false; up = null; err = ""; clean = true; paint(); }
    else if (k === "pick") document.getElementById("pf-file").click();
    else if (k === "scan") { x = val("pw"); if (busy) return; open = true; busy = "parse"; paint(); call("parse", { scan: true, password: x }, parsed); }
    else if (k === "up-apply") {
      var y = val("upym") || up.ym;
      act("apply", { ym: y, date: up.date, file: up.file, rows: up.rows, skip: up.skip }, "", function (r) { if (r.ok) { sel = y; up = null; open = false; KIT.toast(ml(y, 1) + " 반영했어요 · 추가 " + r.n.added + " · 바뀜 " + r.n.changed + " · 지움 " + r.n.removed); call("bench", {}, function (q) { if (q.ok) { got(q); paint(); } }); } });
    }
    else if (k === "prev") go(-1);
    else if (k === "next") go(1);
    else if (k === "month") act("month", { ym: sel, goal: val("goal"), realized: val("real"), dividend: val("div"), memo: val("memo") }, ml(sel, 1) + " 기록을 저장했어요");
    else if (k === "goals") act("goals", { from: val("gfrom"), to: val("gto"), start: val("gstart"), deposit: val("gdep"), rate: val("grate") }, "달마다 목표를 만들었어요");
    else if (k === "goals-clear") { if (confirm2(b, "정말 지울까요?")) act("goals-clear", {}, "목표를 지웠어요"); }
    else if (k === "add") { addOpen = !addOpen; paint(); }
    else if (k === "hold") act("hold", { ym: sel, broker: val("hb"), name: val("hn"), principal: val("hp"), value: val("hv") }, "넣었어요");
    else if (k === "month-del") { if (confirm2(b, "정말 지울까요?")) act("month-del", { ym: sel }, ml(sel, 1) + " 기록을 지웠어요", function (r) { if (r.ok && D.months.length && !month(sel)) sel = D.months[D.months.length - 1].ym; }); }
    if (k) return;
    x = e.target.closest("[data-pf-del]");
    if (x) { if (confirm2(x, "뺄까요?")) { var s = x.getAttribute("data-pf-del"), c = s.indexOf("|"); act("hold-del", { ym: sel, broker: s.slice(0, c), name: s.slice(c + 1) }, "이 달 기록에서 뺐어요"); } return; }
    x = e.target.closest("[data-pf-review]");
    if (x && !busy) {
      var ym = x.dataset.pfReview;
      if (sel !== ym) { sel = ym; clean = true; paint(); }
      var field = document.getElementById(val("real") === "" ? "pf-real" : "pf-div");
      field.focus(); field.scrollIntoView({ block: "center" });
      return;
    }
    x = e.target.closest("[data-pf-ym]");
    if (x) { sel = x.getAttribute("data-pf-ym"); clean = true; paint(); }
  });
  // 지우기는 두 번 눌러야 함
  function confirm2(b, t) {
    if (b.getAttribute("data-sure")) return true;
    var o = b.textContent; b.setAttribute("data-sure", "1"); b.textContent = t; b.classList.add("sure");
    setTimeout(function () { if (b.isConnected) { b.removeAttribute("data-sure"); b.textContent = o; b.classList.remove("sure"); } }, 3000);
    return false;
  }
  document.addEventListener("change", function (e) {
    if (!here(e)) return;
    if (e.target.id === "pf-file" && e.target.files[0]) { read(e.target.files[0]); return; }
    if (e.target.hasAttribute("data-nw-cls")) { window.NetWorthView.change(e, ctx()); return; }
    var k = e.target.getAttribute("data-pf-br");
    if (k && up) { up.skip = up.skip.filter(function (x) { return x !== k; }); if (!e.target.checked) up.skip.push(k); paint(); }
    if (e.target.id === "pf-upym" && up) { up.moved = e.target.value !== up.ym; paint(); }
  });
  document.addEventListener("input", function (e) {
    var x = e.target; if (!here(e) || !x.hasAttribute("data-pf-money")) return;
    var neg = /^\s*[-−]/.test(x.value), d = x.value.replace(/[^\d]/g, "").replace(/^0+(?=\d)/, ""), tail = x.value.length - x.selectionStart;
    x.value = (neg ? "-" : "") + d.replace(/\B(?=(\d{3})+$)/g, ","); try { x.setSelectionRange(Math.max(0, x.value.length - tail), Math.max(0, x.value.length - tail)); } catch (er) {}
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.isComposing || !here(e) || e.target.tagName !== "INPUT") return;
    var f = e.target.closest(".pf-form"), r = e.target.closest(".nw-t tr"), b = f ? f.querySelector(".pf-b.on") : r && r.querySelector("[data-nw=save]"); if (b) { e.preventDefault(); b.click(); }
  });
  ["dragover", "dragleave", "drop"].forEach(function (t) {
    document.addEventListener(t, function (e) {
      if (!document.getElementById("iv-pf")) return;   // 이 화면에서는 파일을 놓아도 페이지가 넘어가지 않게
      e.preventDefault();
      var z = document.getElementById("pf-drop"); if (z) z.classList.toggle("on", t === "dragover");
      if (t === "drop" && e.dataTransfer && e.dataTransfer.files[0] && D) { up = null; read(e.dataTransfer.files[0]); }
    });
  });

  window.PerfView = { html: function () { return '<div id="iv-pf"' + (hide ? ' class="hid"' : "") + ">" + inner() + "</div>"; }, enter: function () { if (Date.now() - tried > 5000) load(); }, paint: paint };
})();
