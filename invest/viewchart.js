/* '신호' 화면의 차트 — 캔들 + 일목균형표 + 20·120일선, 고른 관점의 근거를 그 위에 표시한다.
 * 자료는 scripts/viewproof.py가 판단에 쓴 일봉으로 만든 data/view-charts.js. 여기서는 그리기만 하고 새로 계산하지 않는다.
 * ViewChart.draw(자료, 설정) → {svg, at(x좌표) → 봉 자리, x(자리), y(가격), v(y좌표) → 가격, snap, mine}. 화면에 붙이는 일은 viewsig.js가 한다.
 * 직접 그은 선 = {id, t: "l" 추세선 | "h" 수평선, a: [날짜, 가격], b: [날짜, 가격], n: 두 점 사이의 봉 수, x: 오른쪽으로 연장}. 수평선은 a만 쓴다.
 * 30분·1시간 봉(scripts/intraday.py)도 같은 모양이다. 날짜가 YYYYMMDDHHMM이고, m = 몇 분 봉, r = 미국 본장에 걸친 봉(1·0). 추세선은 있는 봉 안에서만 긋는다.
 * 일봉 자료의 now = 아직 굳지 않은 오늘 봉 {d, o, h, l, c, v, live}. 마지막 봉 바로 다음 자리(n)에 흐리게 얹기만 하고, 선과 근거는 끝난 봉으로만 그린다.
 * 봉 자리는 날마다 밀리므로 날짜로 적어 두고 그릴 때마다 자리를 찾는다. */
(function (root) {
  "use strict";
  var AHEAD = 26, LEFT = 6, RIGHT = 74, TOP = 16, AXIS = 22;
  // 이름, 자료 이름, 무엇을 보여 주나
  var LINES = [["t", "전환선", "9일 고가·저가의 가운데"], ["k", "기준선", "26일 고가·저가의 가운데"], ["x", "후행스팬", "오늘 종가를 26일 앞자리에"], ["cloud", "구름", "선행스팬 1·2 사이"], ["m20", "20일선", "20일 평균"], ["m120", "120일선", "120일 평균"]];

  function esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function f1(v) { return v.toFixed(1); }
  function value(C, k, i) { return k === "x" ? C.c[i + AHEAD] : (C[k] || [])[i]; }

  function date(d) { return Date.UTC(+d.slice(0, 4), d.slice(4, 6) - 1, +d.slice(6)); }
  /** d에서 평일로 k일 뒤(음수면 앞). 앞날은 쉬는 날을 모르니 평일로 센다 (viewproof.expiries와 같다) */
  function shift(d, k) {
    var t = date(d), s = k < 0 ? -1 : 1;
    for (k = Math.abs(k); k > 0;) { t += s * 864e5; var w = new Date(t).getUTCDay(); if (w && w < 6) k--; }
    return new Date(t).toISOString().slice(0, 10).replace(/-/g, "");
  }
  function weekdays(a, b) { var k = 0; for (var t = date(a) + 864e5, z = date(b); t <= z; t += 864e5) { var w = new Date(t).getUTCDay(); if (w && w < 6) k++; } return k; }
  /** 봉 자리 → 날짜 (분봉은 있는 봉 안으로) */
  function dayOf(C, i) { var n = C.d.length; if (C.m) return C.d[Math.max(0, Math.min(n - 1, i))]; if (i >= n && C.now) return i === n ? C.now.d : shift(C.now.d, i - n); return i >= n ? shift(C.d[n - 1], i - n + 1) : i < 0 ? shift(C.d[0], i) : C.d[i]; }
  /** 날짜 → 봉 자리. 장이 없던 날은 바로 앞의 봉 */
  function slotOf(C, d) {
    var n = C.d.length, lo = 0, hi = n - 1;
    if (C.m && (d > C.d[n - 1] || d < C.d[0])) return d < C.d[0] ? -1 : n - 1;
    if (d > C.d[n - 1] && C.now) return d < C.now.d ? n - 1 : n + weekdays(C.now.d, d);
    if (d > C.d[n - 1]) return n - 1 + weekdays(C.d[n - 1], d);
    if (d < C.d[0]) return -weekdays(d, C.d[0]);
    while (lo < hi) { var m = (lo + hi + 1) >> 1; if (C.d[m] <= d) lo = m; else hi = m - 1; }
    return lo;
  }
  /** 추세선 두 점의 자리. 첫 점이 1년 밖으로 밀려나면 그을 때 세어 둔 봉 수로 기울기를 지킨다 */
  function place(C, m) { var b = slotOf(C, m.b[0]), a = slotOf(C, m.a[0]); return [a < 0 ? b - m.n : a, b]; }
  /** 추세선이 i 자리에서 지나는 가격. 선이 거기까지 가지 않으면 null */
  function lineAt(C, m, i) {
    if (m.t === "h") return m.a[1];
    var p = place(C, m); if (p[0] === p[1] || i < p[0] || (i > p[1] && !m.x)) return null;
    return m.a[1] + (m.b[1] - m.a[1]) * (i - p[0]) / (p[1] - p[0]);
  }
  /** 관점의 근거가 보이도록 몇 봉을 보여 줄지 */
  function span(C, ev, range) {
    var n = C.d.length, win = Math.min(n, (ev && ev.win) || range), low = n;
    if (ev) {
      (ev.path || []).concat(ev.dot || []).forEach(function (p) { low = Math.min(low, p[0]); });
      (ev.zone || []).concat(ev.seg || []).forEach(function (p) { low = Math.min(low, p[0]); });
      (ev.band || []).concat(ev.line || []).forEach(function (p) { low = Math.min(low, p.i); });
      if (low < n - win) win = Math.min(n, n - low + 6);
    }
    return { from: n - win, win: win, ahead: win < 40 ? 7 : AHEAD, low: Math.min(low, n - 1) };
  }
  /** 보이는 창 [첫 자리, 칸 수]를 있는 자료 안으로. 칸은 LEAST~전부(1년 + 앞날 26일), 봉이 적어도 5개는 보이게 */
  var LEAST = 15;
  function fit(C, f, count) {
    var n = C.d.length, all = n + AHEAD;
    count = Math.max(Math.min(LEAST, all), Math.min(all, count));
    return [Math.max(0, Math.min(f, all - count, n - 5)), count];
  }
  /** 창을 k배로 (1보다 작으면 확대). u = 그대로 둘 자리, 창의 왼쪽 0 ~ 오른쪽 1 */
  function zoom(C, view, k, u) { var c = fit(C, 0, view[1] * k)[1]; return fit(C, view[0] + (view[1] - c) * u, c); }
  function nice(lo, hi, want) {
    var raw = (hi - lo) / want, p = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), s = [1, 2, 2.5, 5, 10].filter(function (m) { return m * p >= raw; })[0] * p, out = [];
    for (var v = Math.ceil(lo / s) * s; v <= hi + 1e-9; v += s) out.push(v);
    return out;
  }
  /** 겹치는 글자를 아래로 밀어 띄운다 */
  function spread(ls, gap, top, bottom) {
    ls.sort(function (a, b) { return a.y - b.y; });
    ls.forEach(function (l, i) { l.y = Math.max(l.y, top, i ? ls[i - 1].y + gap : -1e9); });
    for (var i = ls.length - 1, max = bottom; i >= 0; i--, max -= gap) if (ls[i].y > max) ls[i].y = max; else break;
    return ls;
  }
  function amount(v, unit) {
    var a = Math.abs(v), s = v > 0 ? "+" : v < 0 ? "−" : "";
    if (unit === "억") return s + (a >= 1e4 ? (a / 1e4).toFixed(1) + "조" : Math.round(a).toLocaleString("en-US") + "억");
    if (!unit) return a >= 1e8 ? (a / 1e8).toFixed(1) + "억" : a >= 1e4 ? Math.round(a / 1e4).toLocaleString("en-US") + "만" : Math.round(a).toLocaleString("en-US");
    return s + a.toFixed(unit === "bp" ? 0 : 1) + unit;
  }

  /** o = {w, h, range, view: 직접 확대한 창 [첫 자리, 칸 수] (없으면 range), pick, hide: {선: true}, num(값) → 글, stop: [값, 이름], target: [값, 이름]} */
  function draw(C, o) {
    var n = C.d.length, ev = (o.pick && C.ev[o.pick]) || null, hide = o.hide || {}, num = o.num || String;
    var sp = span(C, ev, o.range || 125), view = o.view ? fit(C, o.view[0], o.view[1]) : [sp.from, sp.win + sp.ahead], f0 = view[0], count = view[1];
    var from = Math.floor(f0 + 1e-6), end = Math.min(n - 1 + AHEAD, Math.ceil(f0 + count - 1e-6) - 1), shut = Math.min(n - 1, end), plotW = o.w - LEFT - RIGHT, slot = plotW / count, close = count < 60;
    var X = function (i) { return LEFT + (i - f0 + .5) * slot; }, seen = function (i) { return i >= from && i <= end; };
    var laps = function (a, b) { return a <= end && (b == null || b >= from); };  // a~b가 창에 걸치나
    var T = !C.m && C.now && seen(n) ? C.now : null, tail = T ? n : n - 1;  // 오늘 봉이 보이면 지금 가격은 그 봉의 것
    var over = ev && (ev.on || ev.zone || ev.path || ev.seg);          // 가격 위에 그릴 근거가 있으면 나머지 선은 물러난다
    var vol = C.ev.volume && C.ev.volume.panel, panels = (ev && ev.panel) || vol || [];
    var ph = panels.length > 1 ? 82 : 104, gap = 14, area = panels.length * (ph + gap), H = o.h - area - AXIS, bottom = H;

    // ---- 가격 범위: 보이는 캔들 + 가까운 선 + 고른 근거
    var lo = Infinity, hi = -Infinity, i, k;
    for (i = from; i <= shut; i++) { lo = Math.min(lo, C.l[i]); hi = Math.max(hi, C.h[i]); }
    if (T) { lo = Math.min(lo, T.l); hi = Math.max(hi, T.h); }
    var room = hi - lo || hi * .02, min = lo, max = hi;
    var reach = function (v, far) { if (v != null && v > lo - room * far && v < hi + room * far) { min = Math.min(min, v); max = Math.max(max, v); } };
    for (i = from; i <= end; i++) {
      ["t", "k", "m20", "m120"].forEach(function (q) { if (!hide[q]) reach(C[q][i], .3); });
      if (!hide.cloud) { reach(C.a[i], .3); reach(C.b[i], .3); }
    }
    if (ev) {
      (ev.path || []).concat(ev.dot || []).forEach(function (p) { if (seen(p[0])) reach(p[1], 1); });
      (ev.seg || []).forEach(function (p) { if (laps(p[0], p[1])) reach(p[2], 1); });
      (ev.zone || []).forEach(function (p) { if (laps(p[0], p[1])) { reach(p[2], 1); reach(p[3], 1); } });
      (ev.line || []).forEach(function (z) { if (seen(n - 1)) reach(z.v[z.v.length - 1], .6); });
      (ev.band || []).forEach(function (b) { b.lo.concat(b.hi).forEach(function (v, j) { if (seen(b.i + j % b.lo.length)) reach(v, .3); }); });
    }
    var marks = over || !seen(n - 1) ? [] : [o.stop && ["stop", o.stop], o.target && ["target", o.target]].filter(Boolean);
    marks.forEach(function (m) { reach(m[1][0], .5); });
    var pad = (max - min) * .05; min -= pad; max += pad;
    var Y = function (v) { return TOP + (max - v) / (max - min) * (bottom - TOP); };
    var inside = function (v) { return v >= min && v <= max; };

    var out = [], labels = [], right = LEFT + plotW;
    var text = function (x, y, t, cls, anchor) { return '<text x="' + f1(x) + '" y="' + f1(y) + '" class="' + cls + '"' + (anchor ? ' text-anchor="' + anchor + '"' : "") + ">" + esc(t) + "</text>"; };
    var hline = function (x1, x2, y, cls) { return '<line x1="' + f1(x1) + '" x2="' + f1(x2) + '" y1="' + f1(y) + '" y2="' + f1(y) + '" class="' + cls + '"/>'; };
    var vline = function (x, y1, y2, cls) { return '<line x1="' + f1(x) + '" x2="' + f1(x) + '" y1="' + f1(y1) + '" y2="' + f1(y2) + '" class="' + cls + '"/>'; };
    var line = function (get, a, b, y) {
      var d = "", on = false;
      for (var j = Math.max(a, from); j <= Math.min(b, end); j++) { var v = get(j); if (v == null) { on = false; continue; } d += (on ? "L" : "M") + f1(X(j)) + " " + f1(y(v)); on = true; }
      return d;
    };
    var tone = function (s) { return s > 0 ? "up" : s < 0 ? "dn" : "fl"; };

    // ---- 눈금
    var last = T ? T.c : C.c[n - 1], live = seen(tail) && inside(last), tagY = live ? Y(last) : -1e4;  // 지난날만 볼 때는 지금 가격표를 뗀다
    nice(min, max, 8).forEach(function (v) {
      var y = Y(v); if (y < TOP - 2 || y > bottom) return;
      out.push(hline(LEFT, right, y, "vc-grid"));
      if (Math.abs(y - tagY) > 13) out.push(text(right + 6, y + 4, num(v), "vc-tick"));
    });
    var px = -1e9, foot = o.h - 6;
    if (C.m) {  // 분봉: 날이 바뀌는 자리마다 날짜, 사이가 넓으면 시각도
      var put = [], hour = slot * 60 / C.m, every = [1, 2, 3, 6, 12].filter(function (q) { return q * hour >= 58; })[0], far = function (x, gap) { return x > LEFT + 8 && put.every(function (q) { return Math.abs(q - x) >= gap; }); };
      if (C.r) for (i = from; i <= shut; i++) {  // 미국 본장을 옅게 깐다
        if (!C.r[i]) continue;
        var r0 = i; while (i < shut && C.r[i + 1]) i++;
        var rx = Math.max(LEFT, X(r0) - slot / 2), rw = Math.min(right, X(i) + slot / 2) - rx;
        out.push('<rect x="' + f1(rx) + '" y="' + TOP + '" width="' + f1(rw) + '" height="' + f1(o.h - AXIS - TOP) + '" class="vc-open"/>');
        if (rw > 44) out.push(text(rx + rw / 2, TOP + 10, "본장", "vc-tick", "middle"));
      }
      for (i = Math.max(from, 1); i <= shut; i++) {
        if (C.d[i].slice(0, 8) === C.d[i - 1].slice(0, 8) || X(i) - slot / 2 < LEFT - 1) continue;
        out.push(vline(X(i) - slot / 2, TOP, o.h - AXIS, "vc-grid"));
        if (far(X(i), 40)) { put.push(X(i)); out.push(text(X(i), foot, +C.d[i].slice(4, 6) + "/" + +C.d[i].slice(6, 8), "vc-tick", "middle")); }
      }
      if (every) for (i = from; i <= shut; i++) if (C.d[i].slice(10) === "00" && +C.d[i].slice(8, 10) % every === 0 && far(X(i), 44)) { put.push(X(i)); out.push(text(X(i), foot, +C.d[i].slice(8, 10) + "시", "vc-tick", "middle")); }
    } else for (var ds = T ? C.d.concat(T.d) : C.d, week = function (d) { return new Date(date(d)).getUTCDay(); }, i = Math.max(from, 1); i <= (T ? n : shut); i++) {
      if (X(i) - slot / 2 < LEFT - 1) continue;
      var m1 = ds[i].slice(4, 6), day = close ? week(ds[i]) < week(ds[i - 1]) : m1 !== ds[i - 1].slice(4, 6);
      if (!day) continue;
      out.push(vline(X(i) - slot / 2, TOP, o.h - AXIS, "vc-grid"));
      if (X(i) - px < 40) continue;
      px = X(i); out.push(text(px, foot, close ? +m1 + "/" + +ds[i].slice(6) : m1 === "01" ? "’" + ds[i].slice(2, 4) + " 1월" : +m1 + "월", "vc-tick", "middle"));
    }

    // ---- 구름: 선행스팬 1이 위면 양운, 아래면 음운
    var dim = function (q) { return over && (ev.on || []).indexOf(q) < 0 ? " dim" : ""; };
    out.push('<g clip-path="url(#vc-clip)">');
    if (!hide.cloud) {
      var run = null, flush = function () { if (run && run.top.length > 1) out.push('<path d="M' + run.top.concat(run.low.slice().reverse()).join("L") + 'Z" class="vc-cloud ' + (run.s > 0 ? "up" : "dn") + dim("cloud") + '"/>'); run = null; };
      for (i = from; i <= end; i++) {
        var a = C.a[i], b = C.b[i]; if (a == null || b == null) { flush(); continue; }
        var s = a >= b ? 1 : -1;
        if (run && run.s !== s) {  // 두 선이 만나는 자리에서 색을 나눈다
          var a0 = C.a[i - 1], b0 = C.b[i - 1], r = (a0 - b0) / ((a0 - b0) - (a - b)), cross = f1(X(i - 1 + r)) + " " + f1(Y(a0 + (a - a0) * r));
          run.top.push(cross); run.low.push(cross); flush(); run = { s: s, top: [cross], low: [cross] };
        }
        run = run || { s: s, top: [], low: [] };
        run.top.push(f1(X(i)) + " " + f1(Y(a))); run.low.push(f1(X(i)) + " " + f1(Y(b)));
      }
      flush();
      out.push('<path d="' + line(function (j) { return C.a[j]; }, from, end, Y) + '" class="vc-ln sa' + dim("cloud") + '"/><path d="' + line(function (j) { return C.b[j]; }, from, end, Y) + '" class="vc-ln sb' + dim("cloud") + '"/>');
    }

    // ---- 고른 관점의 자리 (캔들 아래에 깐다)
    var words = [];
    ((ev && ev.zone) || []).forEach(function (z) {
      if (!laps(z[0], z[1])) return;
      var x1 = X(z[0]) - slot / 2, x2 = X(z[1]) + slot / 2, y1 = Y(z[3]), y2 = Y(z[2]);
      out.push('<rect x="' + f1(x1) + '" y="' + f1(y1) + '" width="' + f1(x2 - x1) + '" height="' + f1(Math.max(1, y2 - y1)) + '" class="vc-zone ' + tone(z[4]) + '"/>');
      words.push(x2 - x1 > 90 ? text(Math.max(LEFT, x1) + 6, z[4] > 0 ? y2 - 7 : y1 + 15, z[4] > 0 ? "롱 자리" : "숏 자리", "vc-word " + tone(z[4])) : text(x2 + 6 + (T && z[1] === n - 1 ? slot : 0), (y1 + y2) / 2 + 4, z[4] > 0 ? "오르며 여기서 끝나면 롱" : "내리며 여기서 끝나면 숏", "vc-word " + tone(z[4])));
    });
    ((ev && ev.band) || []).forEach(function (z) {
      var runs = [], r = null;  // 끊긴 데마다 따로 칠하고, 이름은 가장 긴 조각 앞에
      z.lo.forEach(function (v, j) { if (v == null || !seen(z.i + j)) { r = null; return; } if (!r) runs.push(r = []); r.push(j); });
      runs.forEach(function (r) {
        var half = r.length > 1 ? 0 : slot / 2, at = function (edge, dx) { return function (j) { return f1(X(z.i + j) + dx) + " " + f1(Y(edge[j])); }; };
        out.push('<path d="M' + r.map(at(z.hi, -half)).concat(half ? r.map(at(z.hi, half)) : [], half ? r.map(at(z.lo, half)) : [], r.slice().reverse().map(at(z.lo, -half))).join("L") + 'Z" class="vc-zone ' + tone(z.s) + '"/>');
      });
      r = runs.sort(function (a, b) { return b.length - a.length; })[0];
      var tx = r && X(z.i + r[0]) - 6, room2 = tx > LEFT + 50;  // 왼쪽에 자리가 없으면 띠 안에 적는다
      if (r) words.push(text(room2 ? tx : Math.max(LEFT, tx) + 8, Y((z.lo[r[0]] + z.hi[r[0]]) / 2) + 4, z.s > 0 ? "롱 자리" : "숏 자리", "vc-word " + tone(z.s), room2 ? "end" : ""));
    });
    ((ev && ev.line) || []).forEach(function (z) {
      out.push('<path d="' + line(function (j) { return z.v[j - z.i]; }, z.i, z.i + z.v.length - 1, Y) + '" class="vc-seg"/>');
      var v = z.v[z.v.length - 1]; if (v != null && seen(n - 1) && inside(v)) labels.push({ y: Y(v), t: z.name + " " + num(v) });
    });

    // ---- 선과 캔들
    LINES.forEach(function (l) {
      if (l[0] === "cloud" || hide[l[0]]) return;
      out.push('<path d="' + line(function (j) { return value(C, l[0], j); }, from, shut, Y) + '" class="vc-ln ' + l[0] + dim(l[0]) + '"/>');
    });
    var bw = Math.max(1, Math.min(26, slot * .68)), wick = ["", ""], body = ["", ""];
    for (i = from; i <= shut; i++) {
      k = C.c[i] >= C.o[i] ? 0 : 1;
      var x = X(i), top = Y(Math.max(C.o[i], C.c[i])), h = Math.max(1, Math.abs(Y(C.o[i]) - Y(C.c[i])));
      wick[k] += "M" + f1(x) + " " + f1(Y(C.h[i])) + "V" + f1(Y(C.l[i]));
      body[k] += "M" + f1(x - bw / 2) + " " + f1(top) + "h" + f1(bw) + "v" + f1(h) + "h" + f1(-bw) + "z";
    }
    ["up", "dn"].forEach(function (c, q) { out.push('<path d="' + wick[q] + '" class="vc-wick ' + c + '"/><path d="' + body[q] + '" class="vc-body ' + c + '"/>'); });
    if (T) {
      var tx1 = X(n), ty = Y(Math.max(T.o, T.c));
      out.push('<g class="vc-today' + (slot < 6 ? " thin" : "") + '"><path d="M' + f1(tx1) + " " + f1(Y(T.h)) + "V" + f1(Y(T.l)) + '" class="vc-wick ' + (T.c >= T.o ? "up" : "dn") + '"/><path d="M' + f1(tx1 - bw / 2) + " " + f1(ty) + "h" + f1(bw) + "v" + f1(Math.max(1, Math.abs(Y(T.o) - Y(T.c)))) + "h" + f1(-bw) + 'z" class="vc-body ' + (T.c >= T.o ? "up" : "dn") + '"/></g>');
    }
    if (live) out.push(hline(X(tail), right, tagY, "vc-now"));

    // ---- 고른 관점의 모양·가격선·표시 (캔들 위)
    if (ev && ev.path) out.push('<path d="' + ev.path.map(function (p, j) { return (j ? "L" : "M") + f1(X(p[0])) + " " + f1(Y(p[1])); }).join("") + '" class="vc-path"/>');
    ((ev && ev.seg) || []).forEach(function (s) {
      if (!inside(s[2]) || !laps(s[0], s[1])) return;
      out.push(hline(X(s[0]), s[1] == null ? right : X(s[1]) + slot / 2, Y(s[2]), "vc-seg"));
      labels.push({ y: Y(s[2]), t: s[3] + " " + num(s[2]) });
    });
    marks.forEach(function (m) {
      if (!inside(m[1][0])) return;
      out.push(hline(X(Math.max(from, n - 12)), right, Y(m[1][0]), "vc-seg"));
      labels.push({ y: Y(m[1][0]), t: m[1][1] + " " + num(m[1][0]) });
    });
    ((ev && ev.mark) || []).forEach(function (m) {
      if (!seen(m[0])) return;
      out.push(vline(X(m[0]), TOP, bottom, "vc-mark")); words.push(text(X(m[0]), TOP + 10, m[1], "vc-lb", "middle"));
    });
    ((ev && ev.dot) || []).forEach(function (d) {
      if (!seen(d[0])) return;
      out.push('<circle cx="' + f1(X(d[0])) + '" cy="' + f1(Y(d[1])) + '" r="4.5" class="vc-dot"/>');
      var y = Y(d[3] > 0 ? Math.max(C.h[d[0]], d[1]) : Math.min(C.l[d[0]], d[1]));
      words.push(text(X(d[0]), Math.max(TOP + 10, Math.min(bottom - 4, y + (d[3] > 0 ? -9 : 18))), d[2], "vc-lb b", "middle"));
    });
    out.push('</g><g class="vc-my">' + mine(o.mine || [], o.sel) + "</g>");
    // 가격선 이름은 오른쪽 빈 자리에, 선 바로 위에 붙인다
    spread(labels, 15, TOP + 12, bottom - 2).forEach(function (l) { out.push(text(right - 4, l.y - 4, l.t, "vc-lb", "end")); });
    out = out.concat(words);
    if (live) out.push('<rect x="' + (right + 1) + '" y="' + f1(tagY - 10) + '" width="' + (RIGHT - 3) + '" height="20" rx="5" class="vc-tag"/>' + text(right + 6, tagY + 4, num(last), "vc-tagt"));

    // ---- 아래 칸: 관점의 숫자. 기준(점선)을 넘은 날만 그 숫자가 가리키는 쪽 색
    panels.forEach(function (p, q) { out.push(panel(p, H + gap + q * (ph + gap), ph)); });
    function panel(p, y0, h) {
      var g = [], base = y0 + 18, hh = h - 18, j, v, top = 0, low = 0, cutAt = function (j) { return Array.isArray(p.cut) ? p.cut[Math.min(j, p.cut.length - 1)] : p.cut; };
      var vals = p.v || p.line, lastAt = -1;
      for (j = 0; j < vals.length; j++) if (vals[j] != null) lastAt = j;
      if (p.line) { top = -Infinity; low = Infinity; }
      for (j = from; j <= Math.min(end, vals.length - 1); j++) { v = vals[j]; if (v == null) continue; top = Math.max(top, v); low = Math.min(low, v); }
      if (!p.line && !p.vol && p.cut) { var c = cutAt(vals.length - 1) || 0; top = Math.max(top, c * 1.25); low = Math.min(low, -c * 1.25); }
      if (p.vol && p.cut) for (j = from; j <= shut; j++) top = Math.max(top, (cutAt(j) || 0) * 1.05);
      var soon = p.vol && T && T.v; if (soon) top = Math.max(top, soon);
      if (top === low) top = low + 1;
      var PY = function (v) { return base + (top - v) / (top - low) * hh; };
      g.push(hline(LEFT, right, y0, "vc-edge") + '<g clip-path="url(#vc-clip2)">');
      var ticks = [];
      if (p.line) g.push('<path d="' + line(function (j) { return vals[j]; }, from, shut, PY) + '" class="vc-ln m120"/>');
      else {
        var w = Math.max(1, Math.min(20, slot * .62) * (p.wide || 1)), z = PY(0);
        for (j = from; j <= Math.min(end, vals.length - 1); j++) {
          v = vals[j]; if (v == null) continue;
          var y = PY(v);
          g.push('<rect x="' + f1(X(j) - w / 2) + '" y="' + f1(Math.min(y, z)) + '" width="' + f1(w) + '" height="' + f1(Math.max(1, Math.abs(z - y))) + '" class="vc-bar ' + tone(p.s[j]) + '"/>');
        }
        if (soon) g.push('<g class="vc-today"><rect x="' + f1(X(n) - w / 2) + '" y="' + f1(PY(soon)) + '" width="' + f1(w) + '" height="' + f1(Math.max(1, z - PY(soon))) + '" class="vc-bar fl"/></g>');
        g.push(hline(LEFT, right, z, "vc-zero"));
        if (p.cut) [1, -1].forEach(function (s) {
          if (p.vol && s < 0) return;
          g.push('<path d="' + line(function (j) { var c = cutAt(j); return c == null ? null : c * s; }, from, p.vol || Array.isArray(p.cut) ? shut : end, PY) + '" class="vc-seg"/>');
          var c = cutAt(vals.length - 1), near = c != null && !p.vol && PY(-c) - PY(c) < 14;  // 두 기준이 붙으면 이름은 하나로
          if (c != null && !(near && s < 0)) ticks.push(text(right + 6, (near ? z : PY(c * s)) + 4, p.vol ? "평소 1.4배" : near ? "±" + amount(c, p.unit).slice(1) : amount(c * s, p.unit), "vc-tick"));
        });
        if (ev && ev.panel && seen(lastAt)) g.push('<circle cx="' + f1(X(lastAt)) + '" cy="' + f1(PY(vals[lastAt])) + '" r="3.5" class="vc-dot"/>');  // 판단에 쓴 값
      }
      g.push("</g>" + ticks.join("") + '<text x="' + (LEFT + 2) + '" y="' + f1(y0 + 13) + '" class="vc-lb"><tspan>' + esc(p.name) + '</tspan> <tspan class="b" data-vc-p="' + panels.indexOf(p) + '">' + (lastAt < 0 ? "" : esc(p.line ? num(vals[lastAt]) : amount(vals[lastAt], p.unit))) + "</tspan></text>");
      return g.join("");
    }
    // ---- 직접 그은 선. 끄는 동안에는 이것만 다시 그린다. hint = 붙을 자리 [봉, 가격]
    function mine(list, sel, hint) {
      var g = [], tags = [], tag = [], spot = function (x, y, id, end) { return '<circle cx="' + f1(x) + '" cy="' + f1(y) + '" r="5" class="vc-knob"/><circle cx="' + f1(x) + '" cy="' + f1(y) + '" r="11" class="vc-hit" data-my="' + esc(id) + '" data-my-end="' + end + '"/>'; };
      list.forEach(function (m) {
        var on = m.id === sel, x1 = LEFT, x2 = right, y1 = Y(m.a[1]), y2 = y1, p = null;
        if (m.t !== "h") {
          p = place(C, m); x1 = X(p[0]); x2 = X(p[1]); y2 = Y(m.b[1]);
          if (m.x && x2 > x1 && x2 < right) { y2 = y1 + (y2 - y1) * (right - x1) / (x2 - x1); x2 = right; }
        } else if (inside(m.a[1])) tags.push({ y: y1, t: num(m.a[1]) });
        var d = "M" + f1(x1) + " " + f1(y1) + "L" + f1(x2) + " " + f1(y2);
        g.push('<path d="' + d + '" class="vc-mine' + (on ? " on" : "") + '"/><path d="' + d + '" class="vc-hit" data-my="' + esc(m.id) + '"/>');
        if (on) g.push(p ? spot(X(p[0]), Y(m.a[1]), m.id, "a") + spot(X(p[1]), Y(m.b[1]), m.id, "b") : spot((LEFT + right) / 2, y1, m.id, "all"));
      });
      if (hint) g.push('<circle cx="' + f1(X(hint[0])) + '" cy="' + f1(Y(hint[1])) + '" r="4" class="vc-knob"/>');
      // 수평선 가격은 오른쪽 눈금 자리에. 지금 가격표와 겹치면 비켜 놓는다
      var up = tags.filter(function (t) { return t.y < tagY; }), low = tags.filter(function (t) { return t.y >= tagY; });
      spread(up, 21, TOP - 6, tagY - 21).concat(spread(low.map(function (t) { t.y = Math.max(t.y, tagY + 21); return t; }), 21, tagY + 21, bottom)).forEach(function (t) {
        tag.push('<rect x="' + (right + 1) + '" y="' + f1(t.y - 10) + '" width="' + (RIGHT - 3) + '" height="20" rx="5" class="vc-mytag"/>' + text(right + 6, t.y + 4, t.t, "vc-tagt"));
      });
      return '<g clip-path="url(#vc-clip)">' + g.join("") + "</g>" + tag.join("");
    }
    var at = function (x) { return Math.max(from, Math.min(end, Math.floor((x - LEFT) / slot + f0))); };
    var back = function (y) { return max - (Math.max(TOP - 10, Math.min(bottom, y)) - TOP) / (bottom - TOP) * (max - min); };
    /** 그 자리의 [봉, 가격]. 가까운 봉의 고가·저가(없으면 시가·종가)에 붙는다. free면 붙지 않는다 */
    function snap(x, y, free) {
      var best = null, far = 10, i0 = at(x), w = Math.ceil(far / slot);
      if (!free) for (var j = Math.max(from, i0 - w); j <= Math.min(T ? n : shut, i0 + w); j++) ["h", "l", "o", "c"].forEach(function (q, r) {
        var v = j === n ? T[q] : C[q][j], s = Math.sqrt(Math.pow(X(j) - x, 2) + Math.pow(Y(v) - y, 2)) + (r > 1 ? 4 : 0);
        if (s <= far && (!best || s < best[2])) best = [j, v, s];
      });
      return best ? best.slice(0, 2) : [i0, back(y)];
    }
    return {
      mine: mine, snap: snap, v: back, view: view, slot: slot, share: function (x) { return Math.max(0, Math.min(1, (x - LEFT) / plotW)); }, bars: shut - from + 1, whole: count >= n + AHEAD - .5, bottom: bottom, top: TOP,
      svg: '<svg width="' + o.w + '" height="' + o.h + '" viewBox="0 0 ' + o.w + " " + o.h + '" class="vc" role="img" aria-label="' + esc(o.label || "일봉 차트") + '"><defs><clipPath id="vc-clip"><rect x="' + LEFT + '" y="' + (TOP - 14) + '" width="' + f1(plotW) + '" height="' + f1(bottom - TOP + 16) + '"/></clipPath><clipPath id="vc-clip2"><rect x="' + LEFT + '" y="' + f1(bottom) + '" width="' + f1(plotW) + '" height="' + f1(o.h - bottom) + '"/></clipPath></defs>' +
        out.join("") + '<g class="vc-cx" visibility="hidden"><line class="vc-cxl" y1="' + TOP + '" y2="' + (o.h - AXIS) + '"/><line class="vc-cxh" x1="' + LEFT + '" x2="' + f1(right) + '"/></g></svg>',
      at: at,
      x: X, y: Y, from: from, end: end, n: n, panels: panels
    };
  }
  /** 한 봉에서 읽을 값 [[선, 값]…]. 앞날 자리에는 구름만 있다 */
  function read(C, i) {
    var out = {};
    LINES.forEach(function (l) { out[l[0]] = l[0] === "cloud" ? (C.a[i] == null || C.b[i] == null ? null : [Math.min(C.a[i], C.b[i]), Math.max(C.a[i], C.b[i])]) : (value(C, l[0], i) == null ? null : value(C, l[0], i)); });
    return out;
  }
  root.ViewChart = { draw: draw, read: read, span: span, fit: fit, zoom: zoom, amount: amount, dayOf: dayOf, slotOf: slotOf, place: place, lineAt: lineAt, LINES: LINES, AHEAD: AHEAD };
  if (typeof module !== "undefined") module.exports = root.ViewChart;
})(typeof window !== "undefined" ? window : globalThis);
