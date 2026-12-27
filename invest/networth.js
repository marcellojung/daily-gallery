/* 투자 탭 8번 '내 성과'의 순자산(NET)과 자산 비중(MIX) — invest/perf.js가 그 사이에 끼워 그린다.
 * 자료: D.nw = {items:[{id,name,grp,vals:[[달,금액]]}], cls:{상품:[자산군, 직접 고름?]}, target:{자산군:%}, groups, debt, classes}  (scripts/networth.py)
 * 계산(core)은 node invest/networth.test.js 로 시험한다. */
(function (root) {
  "use strict";
  // ---------------------------------------------------------------- 계산
  function at(vals, ym) { var v = null; vals.forEach(function (x) { if (x[0] <= ym) v = x; }); return v; }  // 그 달에 이어지는 값 [적은 달, 금액]
  function sum(a, f) { return a.reduce(function (s, x) { return s + f(x); }, 0); }
  function lastMonth(D, ym) { var m = null; D.months.forEach(function (x) { if (x.ym <= ym) m = x; }); return m; }
  // line: 그래프용. 적기 전 달은 처음 적은 값으로 잇는다(안 그러면 적기 시작한 달에 순자산이 뛴 것처럼 보임)
  function worth(D, ym, line) {
    var m = lastMonth(D, ym), o = { ym: ym, invest: m ? m.value : 0, from: m ? m.ym : "", asset: 0, debt: 0, items: [] };
    D.nw.items.forEach(function (it) {
      var v = at(it.vals, ym) || (line && it.vals[0]); if (!v) return;
      var debt = D.nw.debt.indexOf(it.grp) >= 0;
      o.items.push({ id: it.id, name: it.name, grp: it.grp, debt: debt, value: v[1], when: v[0] });
      if (debt) o.debt += v[1]; else o.asset += v[1];
    });
    o.net = o.invest + o.asset - o.debt;
    return o;
  }
  // 앞 기록보다 얼마나 달라졌나. 새로 적기 시작한 항목은 늘어난 돈이 아니므로 뺀다
  function change(D, a, b) {
    var A = worth(D, a), B = worth(D, b), old = {}, fresh = 0, d = 0;
    if (A.from) d += B.invest - A.invest; else if (B.from) fresh++;
    A.items.forEach(function (x) { old[x.id] = x; });
    B.items.forEach(function (x) { if (old[x.id]) d += (x.debt ? -1 : 1) * (x.value - old[x.id].value); else fresh++; });
    return { d: d, fresh: fresh };
  }
  // 투자 상품 + 현금·예금을 자산군으로 모으기. add: 이번에 더 넣을 돈
  function mix(D, ym, add) {
    var m = lastMonth(D, ym), by = {}, T = D.nw.target, tot;
    if (m) D.holds.forEach(function (h) { if (h.ym === m.ym) { var c = (D.nw.cls[h.name] || ["기타"])[0]; by[c] = (by[c] || 0) + h.value; } });
    worth(D, ym).items.forEach(function (x) { if (x.grp === "cash") by["현금"] = (by["현금"] || 0) + x.value; });
    tot = sum(Object.keys(by), function (k) { return by[k]; });
    var rows = D.nw.classes.filter(function (c) { return by[c] || (T && T[c]); }).map(function (c) {
      var v = by[c] || 0, t = T ? T[c] || 0 : null;
      return { c: c, v: v, p: tot > 0 ? v / tot * 100 : 0, t: t, gap: t == null || !(tot > 0) ? null : v / tot * 100 - t, move: t == null ? null : tot * t / 100 - v };
    });
    if (T && add > 0) {  // 팔지 않고 새 돈만으로: 모자란 만큼에 비례해 나눔
      var need = sum(rows, function (r) { r.need = Math.max(0, (tot + add) * r.t / 100 - r.v); return r.need; });
      rows.forEach(function (r) { r.put = need ? add * r.need / need : 0; });
      rows.forEach(function (r) { r.after = (r.v + r.put) / (tot + add) * 100; });
    }
    return { total: tot, rows: rows };
  }
  var core = { at: at, worth: worth, change: change, mix: mix };
  if (typeof module !== "undefined" && module.exports) { module.exports = core; return; }

  // ---------------------------------------------------------------- 화면. X: perf.js가 넘겨주는 도구들
  var KIT = root.InvestKit, esc = KIT.esc, form = false, cls = false, plan = 0;
  function money(v) { return Number(v || 0).toLocaleString("en-US"); }
  function netPanel(X) {
    var D = X.D, w = worth(D, X.sel), K = KIT.K(), xs = [], a = D.months.length ? D.months[0].ym : D.now, G = D.nw.groups;
    D.nw.items.forEach(function (it) { if (it.vals[0] && it.vals[0][0] < a) a = it.vals[0][0]; });
    if (a < X.add(D.now, -35)) a = X.add(D.now, -35);
    for (var y = a; y <= D.now; y = X.add(y, 1)) xs.push(y);
    var W = xs.map(function (x) { return worth(D, x, true); }), late = D.nw.items.some(function (it) { return it.vals[0] && it.vals[0][0] > a; }), prev = X.sel > a ? change(D, X.add(X.sel, -1), X.sel) : null;
    var has = w.items.length > 0, live = w.items.filter(function (x) { return x.value || x.when === X.sel; });
    var head = '<div class="nw-top"><div><small>순자산</small><b class="num">' + X.won(w.net) + "<em>원</em></b>" + (prev && prev.d ? '<span class="num ' + KIT.cls(prev.d) + '">지난달보다 ' + X.won(prev.d, 1) + "원</span>" : "") + (prev && prev.fresh ? "<small>새로 적은 " + prev.fresh + "개는 빼고 비교</small>" : "") + "</div>" +
      '<div class="nw-eq"><span>투자 <b class="num">' + X.short(w.invest) + "</b></span><i>+</i><span>그 밖의 자산 <b class=\"num\">" + X.short(w.asset) + "</b></span><i>−</i><span>빚 <b class=\"num\">" + X.short(w.debt) + "</b></span></div></div>";
    var lb = xs.map(function (x) { return +x.slice(5) === 1 ? "'" + x.slice(2, 4) + ".1" : +x.slice(5) + "월"; });
    var ser = [{ n: "순자산", v: W.map(function (x) { return x.net; }), c: K.up, w: 2.2, fill: 1 }];
    if (has) ser.push({ n: "투자 상품", v: W.map(function (x) { return x.from ? x.invest : null; }), c: K.cmp[1], d: "6 4" });
    var chart = !has ? '<div class="empty-s">예금·집·연금·대출처럼 투자 밖의 것을 적으면 순자산이 돼요. 한 번 적으면 다음 달에도 그대로 이어지고, 바뀐 달에만 고치면 돼요.</div>' : xs.length > 1 ? X.legend(ser) + X.chart(lb, ser, 720, 230, X.short) + (late ? '<div class="ivnote">적기 전 달은 처음 적은 값으로 이어 그렸어요. 그때 없던 것이면 앞 달로 가서 0을 적으세요.</div>' : "") : "";
    var row = function (x) {
      return "<tr><td class=\"nmc\">" + esc(x.name) + "<small>" + esc(G[x.grp]) + '</small></td><td class="nw-in"><input id="pf-nw' + x.id + '" value="' + money(x.value) + '" data-pf-money inputmode="numeric" autocomplete="off" aria-label="' + esc(x.name) + ' 금액"><em>원</em></td><td><small>' + (x.when === X.sel ? "이 달에 적음" : X.ml(x.when, 1) + " 값") + '</small></td><td class="x">' +
        '<button class="pf-x" data-nw="save" data-id="' + x.id + '">저장</button><button class="pf-x" data-nw="del" data-id="' + x.id + '" title="적어 둔 달을 모두 지워요">✕</button></td></tr>';
    };
    var part = function (t, l) { return l.length ? '<h4 class="eco-g">' + t + ' <small class="num">' + X.won(sum(l, function (x) { return x.value; })) + '원</small></h4><table class="q nw-t">' + l.map(row).join("") + "</table>" : ""; };
    var add = form || !has ? '<div class="pf-form nw-add"><label class="pf-f"><span>종류</span><select id="pf-nwg">' + Object.keys(G).map(function (k) { return '<option value="' + k + '">' + esc(G[k]) + "</option>"; }).join("") + "</select></label>" +
      X.inp("nwn", "이름", "", { ph: "예: 우리집, 주택담보대출" }) + X.inp("nwv", X.ml(X.sel) + " 금액", "", { money: 1, u: "원", ph: "빚도 양수로" }) + '<div class="pf-row end">' + X.btn("nw-add", "넣기", true) + "</div></div>" : "";
    var list = part("자산", live.filter(function (x) { return !x.debt; })) + part("빚", live.filter(function (x) { return x.debt; }));
    return KIT.panel("NET", X.ml(X.sel, 1) + " 순자산", head + chart, { cls: "c7", ex: w.from && w.from !== X.sel ? "투자는 " + X.ml(w.from, 1) + " 기록" : "" }) +
      KIT.panel("ITM", "투자 밖의 자산과 빚", list + add + '<div class="ivnote">금액을 고치고 저장하면 ' + X.ml(X.sel, 1) + "부터 그 값이 이어져요. 팔았거나 다 갚았으면 0을 적으세요. 증권사 상품은 여기에 적지 마세요(두 번 더해져요).</div>", { cls: "c5", ex: has ? '<button class="pf-x" data-nw="form">' + (form ? "닫기" : "＋ 넣기") + "</button>" : "" });
  }
  function mixPanel(X) {
    var D = X.D, m = mix(D, X.sel, plan), T = D.nw.target, big = Math.max.apply(null, m.rows.map(function (r) { return Math.max(r.p, r.t || 0); }).concat([1]));
    if (!(m.total > 0)) return "";
    var sg = function (v) { return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1); };
    var body = '<table class="q nw-m"><tr><th>자산군</th><th class="l">지금' + (T ? " · 세로줄이 목표" : "") + "</th><th>비중</th><th>목표</th>" + (T ? "<th>차이</th><th>맞추려면</th>" + (plan ? "<th>새 돈만 넣으면</th>" : "") : "") + "</tr>" +
      D.nw.classes.map(function (c) {
        var r = m.rows.filter(function (x) { return x.c === c; })[0];
        if (!r && !cls) return "";
        r = r || { v: 0, p: 0, t: T ? 0 : null, gap: 0, move: 0, put: 0, after: 0 };
        var off = T && r.gap != null && Math.abs(r.gap) >= 5;
        return '<tr><td class="nmc">' + c + '<small class="num">' + X.won(r.v) + '원</small></td><td class="nw-b"><div><i style="width:' + (r.p / big * 100).toFixed(1) + '%"></i>' + (T && r.t ? '<u style="left:' + (r.t / big * 100).toFixed(1) + '%"></u>' : "") + '</div></td><td class="num n">' + r.p.toFixed(1) + '%</td><td class="nw-in"><input id="pf-tg-' + D.nw.classes.indexOf(c) + '" value="' + (r.t || "") + '" inputmode="decimal" autocomplete="off" placeholder="0" aria-label="' + c + ' 목표 비중"><em>%</em></td>' +
          (T ? '<td class="num">' + (off ? "<b>" : "") + sg(r.gap) + "%p" + (off ? "</b>" : "") + '</td><td class="num">' + (Math.abs(r.move) < 1 ? "—" : X.won(Math.abs(r.move)) + "원 " + (r.move > 0 ? "늘리기" : "줄이기")) + "</td>" + (plan ? '<td class="num">' + (r.put >= 1 ? X.won(r.put, 1) + "원" : "—") + "<small> → " + r.after.toFixed(1) + "%</small></td>" : "") : "") + "</tr>";
      }).join("") + "</table>" +
      '<div class="pf-row nw-act">' + (T ? X.inp("nwp", "이번에 넣을 돈", plan ? money(plan) : "", { money: 1, u: "원", ph: "예: 1,000,000" }) + X.btn("nw-plan", "나눠 보기") : "") + '<span class="nw-sp"></span>' +
      '<button class="pf-x" data-nw="cls">' + (cls ? "분류 닫기" : "상품 분류·빠진 자산군 보기") + "</button>" + (T ? '<button class="pf-x" data-nw="target-clear">목표 지우기</button>' : "") + X.btn("nw-target", "목표 비중 저장", !T) + "</div>";
    if (cls) {
      var mo = lastMonth(D, X.sel), hs = mo ? D.holds.filter(function (h) { return h.ym === mo.ym; }) : [], seen = {};
      body += '<h4 class="eco-g">상품 분류 <small>이름으로 짐작한 거예요. 틀린 것만 고치세요</small></h4><div class="nw-c">' + hs.filter(function (h) { return seen[h.name] ? false : (seen[h.name] = 1); }).map(function (h) {
        var k = D.nw.cls[h.name] || ["기타", 0];
        return "<label" + (k[0] === "기타" ? ' class="q"' : "") + "><span>" + esc(h.name) + (k[1] ? " <small>직접</small>" : "") + '</span><select data-nw-cls="' + esc(h.name) + '">' + D.nw.classes.map(function (c) { return "<option" + (c === k[0] ? " selected" : "") + ">" + c + "</option>"; }).join("") + "</select></label>";
      }).join("") + "</div>";
    }
    return KIT.panel("MIX", "자산 비중과 목표", body + '<div class="ivnote">투자 상품과 현금·예금만으로 계산해요(집·연금·빚은 빼요). 목표는 직접 정한 값이고, 세금과 수수료는 계산에 없어요.' + (T ? "" : " 목표 비중을 합이 100%가 되게 적고 저장하면 얼마나 벗어났는지 보여 드려요.") + "</div>", { cls: "c12", ex: "합계 " + X.won(m.total) + "원" });
  }
  // 눌렀을 때. 처리했으면 true
  function click(e, X) {
    var b = e.target.closest("[data-nw]"), p = e.target.closest("[data-pf]"), k = b ? b.getAttribute("data-nw") : p ? p.getAttribute("data-pf") : "", id = b && +b.getAttribute("data-id");
    if (k === "form") { form = !form; X.paint(); }
    else if (k === "cls") { cls = !cls; X.paint(); }
    else if (k === "save") X.act("nw-item", { id: id, ym: X.sel, value: X.val("nw" + id) }, X.ml(X.sel, 1) + " 금액을 저장했어요");
    else if (k === "del") { if (X.sure(b, "지울까요?")) X.act("nw-del", { id: id }, "지웠어요"); }
    else if (k === "nw-add") X.act("nw-item", { ym: X.sel, name: X.val("nwn"), grp: X.val("nwg"), value: X.val("nwv") }, "넣었어요", function (r) { if (r.ok) form = false; });
    else if (k === "nw-plan") { plan = Math.max(0, +X.val("nwp").replace(/[^\d]/g, "") || 0); X.paint(); }
    else if (k === "target-clear") { if (X.sure(b, "지울까요?")) { plan = 0; X.act("nw-target", { target: {} }, "목표 비중을 지웠어요"); } }
    else if (k === "nw-target") {
      var t = {}; X.D.nw.classes.forEach(function (c, i) { var v = X.val("tg-" + i); if (v) t[c] = v; });
      if (!Object.keys(t).length) { KIT.toast("목표 비중을 먼저 적어 주세요"); return true; }
      X.act("nw-target", { target: t }, "목표 비중을 저장했어요");
    } else return false;
    return true;
  }
  function change_(e, X) { var n = e.target.getAttribute("data-nw-cls"); if (n != null) X.act("nw-cls", { name: n, cls: e.target.value }, esc(n) + " → " + esc(e.target.value)); }
  root.NetWorthView = { html: function (X) { return X.D.nw ? netPanel(X) + mixPanel(X) : ""; }, click: click, change: change_ };
})(typeof window !== "undefined" ? window : this);
