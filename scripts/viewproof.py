"""'신호' 화면의 차트 자료: 일봉, 일목균형표·이평선, 관점마다의 근거(어느 가격대, 어느 모양, 어떤 숫자가 기준을 넘었나).

판단(viewsig.view)이 쓴 자료를 그대로 넘겨받아 그린다. 그래서 차트의 마지막 값은 언제나 판단에 쓴 값과 같다 (test_viewproof.py가 확인).
data/view-charts.js (window.VIEW_CHARTS)에 쓰고, 내용이 달라졌을 때만 다시 쓴다. 장이 끝날 때 한 번 바뀐다.

심볼마다 {d, o, h, l, c, v: 일봉, t 전환선, k 기준선, a·b 선행스팬(26일 뒤까지), m20, m120, ev: {관점: 근거}}
근거 = {on: 도드라지게 할 선, zone: [[처음, 끝, 아래, 위, 쪽]], band: [{i, lo[], hi[], s}], line: [{i, v[], name}], seg: [[처음, 끝, 가격, 이름]],
        path: [[자리, 가격]], dot: [[자리, 가격, 이름, 위 1/아래 -1]], mark: [[자리, 이름]], win: 보여 줄 봉 수, panel: [아래 칸]}
아래 칸 = {name, unit, v[], s[] (그 값이 가리키는 쪽: 1 롱, -1 숏, 0 기준 안), cut: 기준값 또는 날마다의 기준값[]}
"""
import hashlib
import json
import os
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

import chartview as V
import viewsig as S
from common import DATA_DIR
from tradesig import sma

SHOW = 250   # 내보내는 봉 수는 적어도 이만큼, 1년이 이보다 길면(선물 258봉 안팎) 1년치 모두
AHEAD = 26   # 선행스팬이 앞서 가는 봉 수
OUT = os.path.join(DATA_DIR, "view-charts.js")


def _r(x):
    if x is None:
        return None
    x = round(x, 3 if abs(x) < 10 else 2)
    return int(x) if x == int(x) else x


def _mid(rows, i, n):
    if i < n - 1 or i >= len(rows):
        return None
    w = rows[i - n + 1:i + 1]
    return (max(x["h"] for x in w) + min(x["l"] for x in w)) / 2


def ichimoku(rows):
    """전환선(9)·기준선(26)·선행스팬1·선행스팬2(52). 선행스팬은 26일 뒤까지. tradesig.cloud와 같은 식"""
    n = len(rows)
    t, k, w = [_mid(rows, i, 9) for i in range(n)], [_mid(rows, i, 26) for i in range(n)], [_mid(rows, i, 52) for i in range(n)]
    a = [None if i < 26 or k[i - 26] is None else (t[i - 26] + k[i - 26]) / 2 for i in range(n + AHEAD)]
    return t, k, a, [None if i < 26 else w[i - 26] for i in range(n + AHEAD)]


def _upto(rows, days, d):
    return rows[:bisect_right(days, d)]


def _bars(name, unit, pairs, cut):
    return {"name": name, "unit": unit, "v": [_r(v) for v, _ in pairs], "s": [s for _, s in pairs], "cut": [_r(x) for x in cut] if isinstance(cut, list) else cut}


def _change(name, days, a, n, cut, b=None, flip=1, unit="%"):
    """날마다 그날까지의 자료로 잰 n일 변화 (b가 있으면 a − b). 마지막 날은 판단처럼 받은 자료 끝까지"""
    da, db, out = [r["d"] for r in a], [r["d"] for r in b or []], []
    for i, d in enumerate(days):
        d = "99999999" if i == len(days) - 1 else d
        x, y = S._chg(_upto(a, da, d), n), S._chg(_upto(b, db, d), n) if b else 0
        z = None if x is None or y is None else x - y
        out.append((z, S._side(z if z is None else z * flip, cut)))
    return _bars(name, unit, out, cut)


def _overnight(name, days, a, cut):
    """국내 장이 열리기 전 간밤의 변화. 마지막 국내 장 뒤에 나온 것은 다음 장 자리(맨 끝 한 칸 뒤)에 놓는다"""
    da, out, was = [r["d"] for r in a], [], None
    for d in list(days) + ["99999999"]:
        got = a[:bisect_right(da, d) - (1 if da and d in da else 0)]
        z = S._chg(got, 1) if got and got[-1]["d"] != was else None  # 간밤에 미국이 쉬었으면 빈칸
        was = got[-1]["d"] if got else None
        out.append((z, S._side(z, cut)))
    return _bars(name, "%", out, cut)


def _flows(name, days, flow, at, n, cut, flip=1):
    """n일 순매수 합계 (억원). at = flow 줄에서의 자리"""
    sums = {flow[i][0]: sum(r[at] or 0 for r in flow[i - n + 1:i + 1]) for i in range(n - 1, len(flow))}
    return _bars(name, "억", [(sums.get(d), S._side(None if sums.get(d) is None else sums[d] * flip, cut) if cut else 0) for d in days], cut)


def context(u, days):
    """차트 밖에서 보는 관점의 아래 칸 {관점: {panel: […]}}. 판단식(viewsig.market_*)과 같은 식을 날마다 되풀이한다"""
    B, fl, ev, kind = u["B"], u["flow"], {}, u["kind"]
    if kind == "us":
        nq = B["NQ=F"]
        ev["semi"] = {"panel": [_change("반도체 − 나스닥, 하루", days, B["^SOX"], 1, .7, nq, unit="%p")]}
        ev["breadth"] = {"panel": [_change("다우 − 나스닥, 5일", days, B["^DJI"], 5, 1.5, nq, unit="%p")]}
        t = B["^TNX"]
        dt, bp = [r["d"] for r in t], []
        for i, d in enumerate(days):
            x = _upto(t, dt, "99999999" if i == len(days) - 1 else d)
            z = (x[-1]["c"] - x[-6]["c"]) * 100 if len(x) > 5 else None
            bp.append((z, S._side(None if z is None else -z, 8)))
        ev["macro"] = {"panel": [_bars("10년 금리, 5일 변화", "bp", bp, 8), _change("유가, 5일 변화", days, B["CL=F"], 5, 4, flip=-1)]}
        oi = [x for x in u["oi"] if x[1]]
        if len(oi) >= 2:
            a, b, dn = [(None, None)] * len(days), [(None, None)] * len(days), [r["d"] for r in nq]
            for (d0, n0), (d1, n1) in zip(oi, oi[1:]):
                p, q, i = _upto(nq, dn, d0), _upto(nq, dn, d1), bisect_right(days, d1) - 1
                if not p or not q or i < 0:
                    continue
                ch, mv = (n1 / n0 - 1) * 100, (q[-1]["c"] / p[-1]["c"] - 1) * 100
                s = 0 if abs(ch) < 3 or abs(mv) < 1 else -1 if ch > 0 > mv else 1 if ch < 0 < mv else 0
                a[i], b[i] = (ch, s), (mv, s)
            ev["oi"] = {"panel": [dict(_bars("나스닥 미결제약정, 한 주 변화", "%", a, 3), wide=3), dict(_bars("그 주의 나스닥", "%", b, 1), wide=3)]}
    if kind == "kr":
        ev["us"] = {"panel": [_overnight("간밤 미국 반도체", days, B["^SOX"], 1)]}
        if len(fl) >= 5:
            ev["foreign"] = {"panel": [_flows("외국인 순매수", days, fl, 1, 1, 3e3)]}
            ev["inst"] = {"panel": [_flows("기관 순매수", days, fl, 2, 1, 3e3)]}
            ev["retail"] = {"panel": [_flows("개인 순매수, 3일 합계", days, fl, 3, 3, 1e4, -1)]}
        two = [None if a is None or b is None else (a + b) / 2 for a, b in zip(_raw(days, B["005930.KS"]), _raw(days, B["000660.KS"]))]
        ev["bigtwo"] = {"panel": [_bars("두 종목 평균, 하루", "%", [(z, S._side(z, 1)) for z in two], 1)]}
        ev["kosdaq"] = {"panel": [_change("코스닥, 하루", days, B["^KQ11"], 1, 1)]}
    if kind == "stock":
        ix, rows = u["index"], u["rows"]
        di, off = [r["d"] for r in ix], len(rows) - len(days)
        closes = [_upto(ix, di, d) for d in days]
        ev["market"] = {"panel": [{"name": u["indexName"], "unit": "", "line": [_r(x[-1]["c"]) if x else None for x in closes]}]}
        rel, cut = [], []
        for i in range(len(days)):
            mine = rows[:off + i + 1]
            a, b = S._chg(mine, 5), S._chg(closes[i], 5)
            wide = V.atr(mine) / mine[-1]["c"] * 100 * 5 ** .5 if len(mine) > 20 else None
            z = None if a is None or b is None or not wide else a - b
            rel.append((z, S._side(None if z is None else z / wide, .5)))
            cut.append(wide and wide * .5)
        ev["rel"] = {"panel": [_bars("이 종목 − 지수, 5일", "%p", rel, cut)]}
        if len(fl) >= 5:
            f, o = _flows("외국인 순매수, 5일 합계", days, fl, 1, 5, 0), _flows("기관 순매수, 5일 합계", days, fl, 2, 5, 0)
            f["s"] = o["s"] = [None if a is None or b is None else 1 if a > 0 and b > 0 else -1 if a < 0 and b < 0 else 0 for a, b in zip(f["v"], o["v"])]
            ev["flow"] = {"panel": [f, o]}
    return ev


def _raw(days, rows):
    dd = [r["d"] for r in rows]
    return [S._chg(_upto(rows, dd, "99999999" if i == len(days) - 1 else d), 1) for i, d in enumerate(days)]


def shape(rows, r, m20, m120, n):
    """차트 안에서 보는 관점의 근거 그림. n = 내보내는 봉 수, 자리는 그 안에서 센다"""
    off, last, px, ev = len(rows) - n, n - 1, rows[-1]["c"], {}
    day = [V.atr(rows[:off + i + 1]) if off + i >= 20 else None for i in range(n)]
    b = r["box"]
    i0, tall = max(0, n - V.BOX), b["hi"] - b["lo"]
    ev["box"] = {"zone": [[i0, last, b["lo"], b["lo"] + .45 * tall, 1], [i0, last, b["lo"] + .75 * tall, b["hi"], -1]],
                 "seg": [[i0, last, b["hi"], "60일 고점"], [i0, last, b["lo"], "60일 저점"]], "dot": [[last, px, "%d%% 자리" % ((px - b["lo"]) / tall * 100 if tall else 50), 1 if b["at"] < 50 else -1]]}
    j0 = max(0, n - 60)

    def off_line(m, k, way=0):  # 이평선에서 그날 하루 움직임의 k배만큼 떨어진 선. way가 있으면 선이 그쪽으로 움직이는 날만
        def ok(j):
            return m[j] is not None and (not way or j >= 5 and m[j - 5] is not None and (m[j] > m[j - 5]) == (way > 0))
        return [m[off + i] + k * day[i] if day[i] is not None and ok(off + i) else None for i in range(j0, n)]
    now = "선보다 %+.1f%%"
    ev["ma20"] = {"on": ["m20"], "band": [{"i": j0, "lo": off_line(m20, 0, 1), "hi": off_line(m20, 1, 1), "s": 1}, {"i": j0, "lo": off_line(m20, -1, -1), "hi": off_line(m20, 0, -1), "s": -1}],
                  "line": [{"i": j0, "v": off_line(m20, V.FAR), "name": "많이 벌어짐"}, {"i": j0, "v": off_line(m20, -V.FAR), "name": "많이 벌어짐"}],
                  "dot": [[last, px, now % ((px / m20[-1] - 1) * 100), 1 if px >= m20[-1] else -1]]}
    ev["ma120"] = {"on": ["m120"], "band": [{"i": j0, "lo": off_line(m120, 0), "hi": off_line(m120, 1.5), "s": 1}, {"i": j0, "lo": off_line(m120, -1.5), "hi": off_line(m120, 0), "s": -1}],
                   "line": [{"i": j0, "v": off_line(m120, 3.8), "name": "받침까지 너무 멂"}], "dot": [[last, px, now % ((px / m120[-1] - 1) * 100), 1 if px >= m120[-1] else -1]]}
    if r.get("cloud"):
        ev["cloud"] = {"on": ["cloud", "t", "k", "x"], "dot": [[last - 5, rows[-6]["c"], "닷새 전", -1 if px >= rows[-6]["c"] else 1], [last, px, "지금", 1 if px >= rows[-6]["c"] else -1]]}
    for k, words in (("hs", ("왼어깨", "", "머리", "", "오른어깨")), ("double", ("첫 번째", "", "두 번째"))):
        g = r[k]
        if not g.get("pts"):
            continue
        p = [(i - off, y) for i, y in g["pts"]]
        ev[k] = {"path": [[i, y] for i, y in p], "s": g["v"], "dot": [[i, y, w, -g["v"]] for (i, y), w in zip(p, words) if w],
                 "seg": [[p[1][0], None, g["neck"], "넥라인"], [p[-1][0], None, g["level"], "깨지면 무효"], [p[-1][0], None, g["target"], "모양의 목표"]]}
    z, span = rows[-1], rows[-1]["h"] - rows[-1]["l"]
    ev["close"] = {"win": 20, "zone": [[last, last, z["l"] + .65 * span, z["h"], 1], [last, last, z["l"], z["l"] + .35 * span, -1]], "dot": [[last, px, "종가", 1]]}
    base, wide = rows[-6]["c"], V.atr(rows[:-5]) * 5 ** .5 * V.STRETCH
    ev["irregular"] = {"win": 30, "path": [[last - 5, base], [last, px]], "seg": [[last - 5, last, base + wide, "이보다 위면 과함"], [last - 5, last, base - wide, "이보다 아래면 과함"]],
                       "dot": [[last - 5, base, "닷새 전", 1 if px < base else -1], [last, px, "%+.1f%%" % ((px / base - 1) * 100), 1 if px >= base else -1]]}
    vs = [x.get("v") or 0 for x in rows]
    if all(vs[-21:]):
        out, cut = [], []
        for i in range(n):
            j = off + i
            w = vs[j - 20:j] if j >= 20 else []
            avg = sum(w) / 20 if w and all(w) else None
            move = rows[j]["c"] - rows[j - 1]["c"] if j else 0
            out.append((vs[j] or None, None if avg is None or not vs[j] else 0 if vs[j] / avg < 1.4 or abs(move) < .3 * day[i] else 1 if move > 0 else -1))
            cut.append(avg and avg * 1.4)
        ev["volume"] = {"panel": [dict(_bars("거래량", "", out, cut), vol=1)]}
    return ev


def expiries(days, rule, months=range(1, 13)):
    """보이는 기간과 앞으로 26일 안의 만기 [[자리, 이름]]"""
    out, t = [], datetime.strptime(days[0], "%Y%m%d")
    ahead, d = [], datetime.strptime(days[-1], "%Y%m%d")
    while len(ahead) < AHEAD:  # 앞날은 쉬는 날을 모르니 평일로 센다
        d += timedelta(days=1)
        if d.weekday() < 5:
            ahead.append(d.strftime("%Y%m%d"))
    whole = list(days) + ahead
    for k in range(0, 15):
        y, m = t.year + (t.month - 1 + k) // 12, (t.month - 1 + k) % 12 + 1
        e = rule(y, m).strftime("%Y%m%d")
        if m in months and whole[0] <= e <= whole[-1]:
            out.append([bisect_right(whole, e) - 1, "동시만기" if m % 3 == 0 else "만기"])
    return out


def year(days):
    """보여 줄 봉 수: 마지막 장에서 1년 전 같은 날까지"""
    first = (datetime.strptime(days[-1], "%Y%m%d") - timedelta(days=365)).strftime("%Y%m%d")
    return min(len(days), max(SHOW, len(days) - bisect_left(days, first)))


def chart(u):
    """판단에 쓴 자료 하나 → 차트 자료"""
    rows = u["rows"]
    n, c = year([r["d"] for r in rows]), [r["c"] for r in rows]
    off, days = len(rows) - n, [r["d"] for r in rows[-n:]]
    t, k, a, b = ichimoku(rows)
    m20, m120 = sma(c, 20), sma(c, 120)
    out = {"d": days}
    for key in "ohlcv":
        out[key] = [_r(r.get(key) or 0) for r in rows[-n:]]
    for key, line in (("t", t), ("k", k), ("a", a), ("b", b), ("m20", m20), ("m120", m120)):
        out[key] = [_r(x) for x in line[off:]]
    ev = dict(shape(rows, u["chart"], m20, m120, n), **context(u, days))
    if u["kind"] != "stock":
        ev["expiry"] = {"mark": expiries(days, S.third_friday if u["kind"] == "us" else S.second_thursday)}
    out["ev"] = {key: _tidy(e) for key, e in ev.items()}
    return out


def _tidy(e):
    """가격은 자릿수를 줄이고 자리(정수)는 그대로"""
    f = lambda x: [f(y) for y in x] if isinstance(x, (list, tuple)) else _r(x) if isinstance(x, float) else x  # noqa: E731
    return {k: [{q: f(w) for q, w in p.items()} if isinstance(p, dict) else f(p) for p in v] if isinstance(v, list) and k != "on" else v for k, v in e.items()}


def write(used, path=OUT):
    """바뀌었을 때만 쓴다. 화면이 새로 읽을지 가리는 표시를 돌려준다"""
    body = json.dumps({s: chart(u) for s, u in used.items()}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    stamp = hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]
    text = 'window.VIEW_CHARTS = {"at":"%s","s":%s};\n' % (stamp, body)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read(60).startswith(text[:40]):
                return stamp
    except OSError:
        pass
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return stamp
