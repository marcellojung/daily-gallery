"""투자 탭 '신호': 국외(나스닥 선물)·국내(코스피)·관심종목을 같은 잣대로 롱·숏·관망으로 판단한다. 주문은 하지 않는다.

- 차트로 읽는 관점은 지수·종목이 똑같이 chartview.py를 쓰고, 시장 관점(반도체 힘, 외국인 수급 등)만 시장마다 따로 더한다.
- 늘 '끝난 장'의 일봉으로만 판단한다. 장중에 신호가 켜졌다 꺼지지 않게 하고, 나중에 다시 계산해도 같은 답이 나오게 한다.
- 규칙과 비중(WEIGHT)은 2026-06-29~12-28 아침 브리핑 123개에서 그 관점이 얼마나 자주, 결론을 정하는 데 쓰였는지로 정했다.
- 저장: data/market.db 의 view_bars(지수·선물 일봉, 한국투자증권). 종목은 tradesig.py가 모으는 sig_bars를 같이 쓴다.
- 결과 한 줄(signal)은 다른 프로그램이 읽을 수 있는 모양이다: side(LONG/SHORT/FLAT), score(-100~100), reasons, stop, target, bar(기준 일봉 날짜).

쓰는 법: python3 scripts/viewsig.py         # 지금 판단을 글로
         python3 scripts/viewsig.py json    # 기계가 읽는 모양으로
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta

import chartview
import kis
import marketdb
import tradesig
from common import DATA_DIR, KST, load_json, now_kst

HAVE = 420                      # 계산에 쓰는 일봉 수 (약 20개월)
RETRY = 1800                    # 받지 못한 일봉을 다시 시도하는 간격(초)
HOLIDAY = 3 * 3600              # 장이 끝나고 이만큼 지나도 그날 봉이 없으면 쉬는 날로 본다
FLAT, STRONG = 15, 40           # 점수가 이 안이면 관망 / 이 이상이면 강한 신호
RULES = "20261228"              # 규칙(chartview·시장 관점·WEIGHT·FLAT)을 정한 날. 규칙을 바꾸면 그날로 고칠 것: 기록을 그 뒤부터 새로 센다
ETF = "069500.KS"               # 코스피200 ETF. 지수보다 시초가가 정확해서 '다음 장' 기록에만 쓴다
BRIEF = os.path.join(DATA_DIR, "viewsig-brief.json")  # 가장 최근 브리핑에서 읽은 판단 (briefing.py가 씀)
LOG = os.path.join(DATA_DIR, "viewsig-log.json")      # 날마다 브리핑과 계산을 나란히 적은 기록 (briefing.py가 씀)
MARKET = {"us": ("NQ=F", "나스닥 선물"), "kr": ("^KS11", "코스피")}
BARS = ["NQ=F", "^SOX", "^DJI", "^TNX", "CL=F", "^KS11", "^KQ11", "005930.KS", "000660.KS", ETF]
SCHEMA = """
CREATE TABLE IF NOT EXISTS view_bars (sym TEXT NOT NULL, d TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (sym, d));
CREATE TABLE IF NOT EXISTS view_at (sym TEXT PRIMARY KEY, at REAL, err TEXT);
"""


# ---------------------------------------------------------------- 자료
def _kr(sym):
    return sym in ("^KS11", "^KQ11") or sym.endswith((".KS", ".KQ"))


def closed_until(sym, now=None):
    """장이 끝나 값이 굳은 마지막 날짜 (YYYYMMDD). 이 날짜까지의 일봉만 쓴다"""
    now = now or now_kst()
    if sym.startswith("KRW-"):               # 업비트 일봉은 09시에 바뀐다
        return (now - timedelta(hours=9, days=1)).strftime("%Y%m%d")
    if _kr(sym):
        return (now if now.strftime("%H%M") >= "1600" else now - timedelta(days=1)).strftime("%Y%m%d")
    # 미국 장은 한국 시각 다음 날 아침에 끝난다 (여름 05~06시, 겨울 06~07시 → 07:15부터 굳은 값으로 본다)
    return (now - timedelta(days=1 if now.strftime("%H%M") >= "0715" else 2)).strftime("%Y%m%d")


def closed_at(sym, now=None):
    """마지막으로 장이 끝난 시각. 일봉은 장이 끝날 때마다 한 번만 받으면 된다"""
    now = now or now_kst()
    d = datetime.strptime(closed_until(sym, now), "%Y%m%d").replace(tzinfo=KST)
    return (d + (timedelta(hours=16) if _kr(sym) else timedelta(days=1, hours=7, minutes=15))).timestamp()


def _db():
    c = marketdb.connect()
    c.executescript(tradesig.SCHEMA + SCHEMA)  # 처음 설치했으면 종목 일봉 표(sig_bars)도 아직 없다
    return c


def page(k, sym, end):
    """한투에서 end까지의 일봉 한 묶음 {날짜: (시, 고, 저, 종, 거래량)}. 지수 50일, 나머지 100일쯤"""
    if _kr(sym) and sym not in kis.KR_INDEX:
        return {r[0]: r[1:] for r in tradesig._page_kr(k, sym[:6], end) if r}
    if sym in kis.KR_INDEX:
        rows = kis.kr_index_daily(k, kis.KR_INDEX[sym], 80, end, vol=True)
    else:
        cls, code = next(x[1:] for x in kis.OVERSEAS_WANT if x[0] == sym)
        rows = kis.overseas_daily(k, cls, code, 140, end, vol=True)
    days = ((datetime.fromtimestamp(r[0], KST), r) for r in rows)
    return {t.strftime("%Y%m%d"): r[1:] for t, r in days if t.weekday() < 5}  # 선물에 어쩌다 주말 날짜로 오는 조각 봉은 뺀다


def history(k, sym, want):
    """거슬러 올라가며 want개까지 모은다"""
    out, end = {}, now_kst()
    while len(out) < want:
        new = {d: r for d, r in page(k, sym, end).items() if d not in out}
        if not new:
            break
        out.update(new)
        end = datetime.strptime(min(new), "%Y%m%d").replace(tzinfo=KST) - timedelta(days=1)
    return out


def _awaited(sym, now):
    """마지막으로 끝난 평일. 이날 봉이 없으면 아직 안 나왔거나 쉬는 날이다"""
    d = datetime.strptime(closed_until(sym, now), "%Y%m%d")
    return (d - timedelta(days=max(0, d.weekday() - 4))).strftime("%Y%m%d")


def fill(k):
    """때가 된 지수·선물 일봉을 받는다. k = 한투. (받은 수, {심볼: 이유})"""
    c, got, bad = _db(), 0, {}
    try:
        at = {r[0]: r[1:] for r in c.execute("SELECT sym, at, err FROM view_at")}
        for s in BARS:
            t, err = at.get(s) or (0, "")
            if time.time() - t < RETRY if err else t >= closed_at(s):
                continue
            err = ""
            try:
                old, rows = dict(c.execute("SELECT d, c FROM view_bars WHERE sym=?", (s,))), {}
                if len(old) >= HAVE:
                    rows = page(k, s, now_kst())
                if not rows or max(old) < min(rows) or any(d in old and abs(rows[d][3] / old[d] - 1) > .01 for d in sorted(rows)[:-3]):
                    rows = history(k, s, HAVE + 60)  # 처음이거나, 오래 비었거나, 액면분할 등으로 옛 값이 바뀌었으면 처음부터
                    c.execute("DELETE FROM view_bars WHERE sym=?", (s,)) if rows else None
                rows = {d: r for d, r in rows.items() if d <= closed_until(s)}  # 아직 움직이는 오늘 봉은 넣지 않는다
                if not rows:
                    raise RuntimeError("일봉 자료 없음")
                c.executemany("INSERT OR REPLACE INTO view_bars VALUES (?,?,?,?,?,?,?)", [(s, d) + tuple(r) for d, r in rows.items()])
                if max(rows) < _awaited(s, now_kst()) and time.time() < closed_at(s) + HOLIDAY:
                    err = "마지막 장이 아직 안 나옴"
                got += 1
            except Exception as e:  # noqa: BLE001
                err = bad[s] = str(e)[:140] or "실패"
            c.execute("INSERT OR REPLACE INTO view_at VALUES (?,?,?)", (s, time.time(), err))
            c.commit()
        return got, bad
    finally:
        c.close()


def load(c, sym, until, table="view_bars"):
    rows = c.execute("SELECT d,o,h,l,c,v FROM %s WHERE sym=? AND d<=? ORDER BY d DESC LIMIT ?" % table, (sym, until, HAVE)).fetchall()
    return [dict(zip("dohlcv", r)) for r in rows[::-1]]


# ---------------------------------------------------------------- 시장 관점 (차트 밖에서 보는 것)
def _chg(rows, n):
    return (rows[-1]["c"] / rows[-1 - n]["c"] - 1) * 100 if rows and len(rows) > n else None


def _side(x, cut):
    return None if x is None else 1 if x >= cut else -1 if x <= -cut else 0


def _above20(rows):
    c = [r["c"] for r in rows[-20:]]
    return None if len(c) < 20 else (c[-1] / (sum(c) / 20) - 1) * 100


def _eok(v):
    return "{:+,.1f}조원".format(v / 1e4) if abs(v) >= 1e4 else "{:+,.0f}억원".format(v)


def third_friday(y, m):
    d = datetime(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def second_thursday(y, m):
    d = datetime(y, m, 8)
    return d + timedelta(days=(3 - d.weekday()) % 7)


def _expiry(day, rule, months=range(1, 13)):
    """다음 만기까지 남은 날 (달력 기준)"""
    t = datetime.strptime(day, "%Y%m%d")
    for k in range(0, 13):
        y, m = t.year + (t.month - 1 + k) // 12, (t.month - 1 + k) % 12 + 1
        if m in months and rule(y, m) >= t:
            return (rule(y, m) - t).days, rule(y, m)
    return None, None


def market_us(B, oi):
    """미국 지수 전용 관점"""
    out, nq, sox = {}, B["NQ=F"], B["^SOX"]
    a, b = _chg(sox, 1), _chg(nq, 1)
    if a is not None and b is not None:
        out["semi"] = {"v": _side(a - b, .7), "fact": "하루 동안 반도체 %+.1f%%, 나스닥 %+.1f%%" % (a, b)}
    a, b = _chg(B["^DJI"], 5), _chg(nq, 5)
    if a is not None and b is not None:
        out["breadth"] = {"v": _side(a - b, 1.5), "fact": "5일 동안 다우 %+.1f%%, 나스닥 %+.1f%%" % (a, b)}
    t, o = B["^TNX"], _chg(B["CL=F"], 5)
    if len(t) > 5 and o is not None:
        bp = (t[-1]["c"] - t[-6]["c"]) * 100
        out["macro"] = {"v": max(-1, min(1, _side(-bp, 8) + _side(-o, 4))), "fact": "5일 동안 10년 금리 %+.0fbp(%.2f%%), 유가 %+.1f%%(%.1f달러)" % (bp, t[-1]["c"], o, B["CL=F"][-1]["c"])}
    oi = [x for x in oi if x[1]]  # 0으로 온 주는 빠진 자료
    if len(oi) >= 2:
        (d1, n1), (d0, n0) = oi[-1], oi[-2]
        p = {r["d"]: r["c"] for r in nq}
        at = lambda d: next((p[x] for x in sorted(p, reverse=True) if x <= d), None)  # noqa: E731
        ch, mv = (n1 / n0 - 1) * 100, (at(d1) / at(d0) - 1) * 100 if at(d1) and at(d0) else 0
        v = 0 if abs(ch) < 3 or abs(mv) < 1 else -1 if ch > 0 and mv < 0 else 1 if mv > 0 and ch < 0 else 0
        out["oi"] = {"v": v, "fact": "%d/%d 기준 한 주에 %+.1f%%, 그동안 지수 %+.1f%%" % (int(d1[4:6]), int(d1[6:]), ch, mv)}
    n, when = _expiry(nq[-1]["d"], third_friday)
    out["expiry"] = {"v": 0, "fact": "%s까지 %d일 (%d/%d)" % ("분기 동시만기" if when.month % 3 == 0 else "월 만기", n, when.month, when.day)}
    return out


def market_kr(B, flow):
    """국내 지수 전용 관점. flow = [(날짜, 외국인, 기관, 개인)…] 억원"""
    out = {}
    a, b = _chg(B["^SOX"], 1), _chg(B["NQ=F"], 1)
    if a is not None and b is not None:
        out["us"] = {"v": _side(a, 1), "fact": "간밤 미국 반도체 %+.1f%%, 나스닥 선물 %+.1f%%" % (a, b)}
    if len(flow) >= 5:
        f, o = flow[-1][1] or 0, flow[-1][2] or 0
        p = sum(r[3] or 0 for r in flow[-3:])
        out["foreign"] = {"v": _side(f, 3e3), "fact": "%s, 5일 합계 %s" % (_eok(f), _eok(sum(r[1] or 0 for r in flow[-5:])))}
        out["inst"] = {"v": _side(o, 3e3), "fact": "%s, 5일 합계 %s" % (_eok(o), _eok(sum(r[2] or 0 for r in flow[-5:])))}
        out["retail"] = {"v": _side(-p, 1e4), "fact": "개인 3일 합계 %s" % _eok(p)}
    x, y = _chg(B["005930.KS"], 1), _chg(B["000660.KS"], 1)
    if x is not None and y is not None:
        out["bigtwo"] = {"v": _side((x + y) / 2, 1), "fact": "하루 동안 삼성전자 %+.1f%%, 하이닉스 %+.1f%%" % (x, y)}
    a, k = _chg(B["^KQ11"], 1), _above20(B["^KQ11"])
    if k is not None and a is not None:
        out["kosdaq"] = {"v": _side(a, 1), "fact": "코스닥 하루 %+.1f%%, 20일선보다 %+.1f%%" % (a, k)}
    n, when = _expiry(B["^KS11"][-1]["d"], second_thursday)
    out["expiry"] = {"v": 0, "fact": "%s까지 %d일 (%d/%d)" % ("분기 동시만기" if when.month % 3 == 0 else "옵션 만기", n, when.month, when.day)}
    return out


def market_stock(rows, index, flow, side):
    """종목 전용 관점. index = 견줄 지수의 일봉, flow = [(날짜, 외국인, 기관, 개인)…], side = 그 지수의 종합 판단"""
    out = {}
    if side:
        out["market"] = {"v": {"LONG": 1, "SHORT": -1}.get(side, 0), "fact": "지수 종합 판단은 %s" % {"LONG": "롱", "SHORT": "숏"}.get(side, "관망")}
    a, b = _chg(rows, 5), _chg([r for r in index if r["d"] <= rows[-1]["d"]], 5)
    if a is not None and b is not None:
        wide = chartview.atr(rows) / rows[-1]["c"] * 100 * 5 ** .5  # 이 종목이 닷새에 보통 움직이는 폭(%)
        out["rel"] = {"v": _side((a - b) / wide, .5), "fact": "5일 동안 %+.1f%%, 지수 %+.1f%%" % (a, b)}
    if len(flow) >= 5:
        f, o = (sum(r[i] or 0 for r in flow[-5:]) for i in (1, 2))
        out["flow"] = {"v": 1 if f > 0 and o > 0 else -1 if f < 0 and o < 0 else 0, "fact": "5일 합계 외국인 %s, 기관 %s" % (_eok(f), _eok(o))}
    return out


# ---------------------------------------------------------------- 종합
# 비중 3 높음 / 2 중간 / 1 낮음 / 0 참고만 (점수에 넣지 않음). 화면에 이 순서대로 보인다
WEIGHT = {
    "us": {"box": 3, "semi": 3, "ma120": 3, "oi": 2, "macro": 2, "breadth": 2, "cloud": 2, "hs": 2, "ma20": 2, "double": 1, "close": 1, "irregular": 1, "volume": 1, "expiry": 0},
    "kr": {"box": 3, "ma120": 3, "foreign": 3, "us": 2, "bigtwo": 2, "retail": 2, "cloud": 2, "hs": 2, "ma20": 2, "kosdaq": 1, "inst": 1, "double": 1, "close": 1, "irregular": 1, "volume": 1, "expiry": 0},
    "stock": {"box": 3, "ma120": 3, "market": 2, "rel": 2, "flow": 2, "cloud": 2, "hs": 2, "ma20": 2, "double": 1, "close": 1, "irregular": 1, "volume": 1},
}


def judge(kind, views, rows, chart):
    """관점들 → 종합 판단. 점수 = 비중을 곱해 더한 값 / 자료가 있는 관점의 비중 합 × 100"""
    w = WEIGHT[kind]
    use = [(k, views[k]) for k in w if k in views]
    total = sum(w[k] for k, v in use if v["v"] is not None)
    score = round(100 * sum(w[k] * v["v"] for k, v in use if v["v"] is not None) / total) if total else 0
    side = "FLAT" if abs(score) < FLAT else "LONG" if score > 0 else "SHORT"
    px, day = rows[-1]["c"], chartview.atr(rows)
    ls = sorted(chartview.levels(rows, chart), key=lambda x: x[1])
    below, above = [x for x in ls if x[1] <= px - .5 * day][::-1], [x for x in ls if x[1] >= px + .5 * day]
    stop, goal = (above, below) if side == "SHORT" else (below, above)
    if not stop:  # 위(아래)로 막아 줄 가격이 없는 신고가·신저가 자리
        stop = [("하루 움직임의 2배", px + (2 if side == "SHORT" else -2) * day)]
    out = {"bar": rows[-1]["d"], "px": px, "side": side, "strong": abs(score) >= STRONG, "score": score,
           "views": [dict({"k": k, "w": w[k], "v": v["v"], "fact": v["fact"]}, **({"level": v["level"]} if v.get("level") is not None else {})) for k, v in use]}
    out["stopWhy"], out["stop"] = stop[0]
    far = [x for x in goal if abs(x[1] - px) >= day]
    if far:
        out["targetWhy"], out["target"] = far[0]
    for x in [out] + out["views"]:  # 원화처럼 큰 값은 정수, 나머지는 소수 둘째 자리
        for k in ("stop", "target", "level"):
            if k in x:
                x[k] = round(x[k]) if abs(x[k]) >= 1000 else round(x[k], 2)
    return out


# ---------------------------------------------------------------- 화면·다른 프로그램용
NAMES = {  # 관점: (이름, 보는 이유, 판단 기준)
    "box": ("박스 위치", "가장 자주 보는 기준. 박스 아래에서 사고 위에서 판다", "최근 60일 범위의 아래 45% 안이면 롱, 위 25% 안이면 숏"),
    "ma120": ("120일선", "내려와 닿으면 받침, 바로 아래에 걸리면 천장", "선 바로 위(하루 움직임 1.5배 안)면 롱, 바로 아래면 숏, 너무 멀리 위면 밟으러 내려온다고 보고 숏"),
    "ma20": ("20일선", "딛고 있는지, 너무 벌어져 쫓으면 안 되는 자리인지", "오르는 선을 딛고 있으면 롱, 내리는 선 바로 아래면 숏. 하루 움직임의 1.5배 넘게 벌어지면 되돌림 쪽"),
    "cloud": ("일목균형표", "구름 안으로 들어오면 구름 상단까지 열린다", "아래에서 구름 안으로 들어오거나 상단을 딛으면 롱, 구름에서 아래로 빠지면 숏"),
    "hs": ("역헤드앤숄더", "오른어깨를 지키면 반등 모양이 완성된다", "역헤드앤숄더에서 오른어깨를 지키면 롱, 헤드앤숄더에서 오른어깨를 못 넘으면 숏"),
    "double": ("쌍바닥·쌍봉", "같은 자리에서 두 번 돌아서면 그 자리를 믿는다", "쌍바닥이면 롱, 쌍봉이면 숏. 목표의 절반을 가면 끝난 모양으로 본다"),
    "close": ("종가 자리", "막판에 끌어올렸는지 눌렸는지로 힘을 읽는다", "그날 범위의 위 35%에서 오르며 끝나면 롱, 아래 35%에서 내리며 끝나면 숏"),
    "irregular": ("과한 움직임", "이유 없이 과하게 움직이면 되돌아온다", "닷새 동안 보통 폭의 1.3배 넘게 내리면 롱, 오르면 숏"),
    "volume": ("거래량", "움직임에 힘이 실렸는지", "20일 평균의 1.4배가 넘으면 그날 방향대로"),
    "semi": ("반도체의 힘", "반도체가 끌어야 진짜 상승으로 본다", "하루 동안 반도체 지수가 나스닥보다 0.7%p 넘게 강하면 롱, 약하면 숏"),
    "breadth": ("다우와 엇갈림", "나스닥만 빠지는지, 돈이 다른 곳으로 도는지", "5일 동안 다우가 나스닥보다 1.5%p 넘게 강하면 롱, 약하면 숏"),
    "macro": ("금리·유가", "유가에서 물가, 금리로 이어지는 부담", "5일 동안 10년 금리 0.08%p 또는 유가 4% 넘게 오르면 숏, 내리면 롱"),
    "oi": ("미결제약정", "내리며 늘면 매도가 쌓인 것, 오르며 줄면 매도가 나간 것", "한 주에 3% 넘게 바뀌고 지수도 1% 넘게 움직였을 때만. 주간 자료라 며칠 늦다"),
    "expiry": ("만기", "만기 앞뒤에는 세력의 목적이 움직임을 만든다", "참고만 하고 점수에는 넣지 않음"),
    "us": ("간밤 미국 반도체", "한국은 미국이 도와줘야 간다", "간밤 미국 반도체 지수가 1% 넘게 오르면 롱, 내리면 숏"),
    "foreign": ("외국인 수급", "지수를 정하는 쪽. 사더라도 팔기 위한 것인지 의심한다", "마지막 날 3천억원 넘게 순매수면 롱, 순매도면 숏"),
    "inst": ("기관 수급", "누가 지수를 받치는지", "마지막 날 3천억원 넘게 순매수면 롱, 순매도면 숏"),
    "retail": ("개인 수급", "개인이 몰려 사면 위로 가기 어렵다고 본다", "3일 동안 개인이 1조원 넘게 팔면 롱, 사면 숏"),
    "bigtwo": ("삼성전자·하이닉스", "두 종목이 지수를 정한다", "하루 평균 1% 넘게 오르면 롱, 내리면 숏"),
    "kosdaq": ("코스닥", "코스피와 따로 힘을 본다", "하루 1% 넘게 오르면 롱, 내리면 숏"),
    "market": ("지수 방향", "종목보다 지수를 먼저 본다", "같은 나라 지수의 종합 판단을 그대로"),
    "rel": ("지수보다 강한가", "지수가 쉴 때 버티는 종목이 강하다", "5일 동안 지수보다 그 종목의 보통 폭 절반 넘게 강하면 롱, 약하면 숏"),
    "flow": ("외국인·기관", "둘이 같이 사는지", "5일 합계가 둘 다 순매수면 롱, 둘 다 순매도면 숏"),
}
# 2026-12-28에 지난 시세로 시험한 결과: 롱·숏이 나온 날 종가에서 5거래일 뒤 평균(%)과 아무 날 평균. 규칙을 바꾸면 다시 시험해서 고칠 것
# chance = 신호를 시세와 어긋나게 밀어 붙여도 롱이 이만큼 나은 비율(%). 5 아래여야 ok로 바꾼다
# same = 브리핑이 방향을 말한 날 가운데 점수도 같은 쪽이던 날 (규칙을 만든 자료라 앞으로는 이보다 낮을 수 있다)
TESTED = {
    "us": {"n": 165, "long": 0.58, "short": 0.27, "any": 0.41, "from": "2022.7", "ok": False, "chance": 29, "same": [37, 56]},
    "kr": {"n": 216, "long": -0.04, "short": 0.53, "any": 0.46, "from": "2022.9", "ok": False, "chance": 93, "same": [40, 63]},
    "stock": {"n": 1794, "long": 1.41, "short": 2.02, "any": 1.49, "from": "2024.8", "ok": False, "note": "지수 방향과 수급은 빼고 시험"},
}


def _flow(c, sym, until, n=260):
    try:
        rows = c.execute("SELECT d,f,o,p FROM flow WHERE sym=? AND d<=? ORDER BY d DESC LIMIT ?", (sym, until, n)).fetchall()[::-1]
    except Exception:  # noqa: BLE001  수급을 아직 한 번도 받지 않았으면 표가 없다
        return []
    return rows if rows and rows[-1][0] == until else []  # 마지막 장의 수급이 아직 없으면 전날 것을 대신 쓰지 않는다


def view(watch, now=None, used=None):
    """화면용 자료 {names, us, kr, stocks, brief, tested, record}. 지수 일봉이 아직 없으면 그 칸은 없음.
    used에 사전을 주면 판단에 쓴 자료를 그대로 담아 준다 {심볼: {kind, rows, chart, B, flow, oi, index}} — 차트가 판단과 어긋나지 않게"""
    now, c, out = now or now_kst(), _db(), {"names": NAMES, "tested": TESTED, "stocks": []}
    try:
        B = {s: load(c, s, closed_until(s, now)) for s in BARS}
        for k, (sym, name) in MARKET.items():
            chart = chartview.read(B[sym])
            if not chart:
                continue
            bar, fl, oi = B[sym][-1]["d"], [], []
            if k == "us":
                late = (now - timedelta(days=4)).strftime("%Y%m%d")  # 화요일 기준 값이 한국 토요일 새벽에 나온다
                oi = c.execute("SELECT date, oi FROM cot WHERE prod='NQ' AND date<=? ORDER BY date", (late,)).fetchall()[-60:]
                ctx = market_us(B, oi)
            else:
                fl = _flow(c, sym, bar)
                ctx = market_kr(B, fl)
            out[k] = dict(judge(k, dict(chart, **ctx), B[sym], chart), sym=sym, name=name)
            if used is not None:
                used[sym] = {"kind": k, "rows": B[sym], "chart": chart, "B": B, "flow": fl, "oi": oi, "index": []}
        for mk in ("kr", "us"):
            for w in watch.get(mk, []):
                s = w["symbol"]
                if s not in tradesig.targets({mk: [w]}):
                    continue
                rows = load(c, s, closed_until(s, now), "sig_bars")
                chart, item = chartview.read(rows), {"sym": s, "name": w.get("name") or s, "n": len(rows)}
                if chart:
                    index, fl = B[MARKET[mk][0]], _flow(c, s, rows[-1]["d"]) if mk == "kr" else []
                    ctx = market_stock(rows, index, fl, (out.get(mk) or {}).get("side"))
                    item.update(judge("stock", dict(chart, **ctx), rows, chart))
                    if used is not None:
                        used[s] = {"kind": "stock", "rows": rows, "chart": chart, "B": B, "flow": fl, "oi": [], "index": index, "indexName": MARKET[mk][1]}
                out["stocks"].append(item)
    finally:
        c.close()
    b = load_json(BRIEF, None)
    if b:
        out["brief"] = b
    out["record"] = record(load_json(LOG, []) or [], B[ETF])
    return out


def asof(day, now=None):
    """그날 아침 8시에 볼 수 있던 자료로 한 지수 판단 {us, kr}. 자료가 덜 모였으면 None (나중에 불러도 같은 답)"""
    at, now = datetime.strptime(day, "%Y%m%d").replace(hour=8, tzinfo=KST), now or now_kst()
    c = _db()
    try:
        got = dict(c.execute("SELECT sym, at FROM view_at WHERE err=''").fetchall())
        if any(got.get(s, 0) < closed_at(s, at) for s in BARS):
            return None
        last = load(c, "^KS11", closed_until("^KS11", at))[-1]["d"]
        if not _flow(c, "^KS11", last) and now - at < timedelta(days=2):  # 수급은 이틀까지 기다리고, 끝내 없으면 빼고 계산
            return None
    finally:
        c.close()
    v = view({}, at)
    return {k: {"side": v[k]["side"], "score": v[k]["score"], "bar": v[k]["bar"], "rules": RULES} for k in MARKET if v.get(k)}


def record(log, etf):
    """규칙을 정한 뒤 나온 브리핑만 센 성적. said = 방향을 말한 날, same = 그 가운데 점수도 같은 쪽,
    next·hit·gain = 국내 '바로 다음 장'을 말한 수, 시초가 뒤 그 방향으로 간 수, 시초가에서 종가까지 평균(%)"""
    new, out = [x for x in log if x["date"] > RULES], {"from": RULES}
    for k in MARKET:
        q = [(x[k]["stance"], x["calc"][k]["score"]) for x in new if ((x.get("calc") or {}).get(k) or {}).get("rules") == RULES]
        said = [a * b for a, b in q if a]
        out[k] = {"n": len(q), "said": len(said), "same": sum(x > 0 for x in said)}
    move = []
    for x in new:
        bar = next((r for r in etf if r["d"] >= x["date"]), None)
        if x["kr"]["next"] and bar and x["published"] < datetime.strptime(bar["d"], "%Y%m%d").strftime("%Y-%m-%dT09:00"):  # 장이 열리기 전에 올라온 말만
            move.append(x["kr"]["next"] * (bar["c"] / bar["o"] - 1) * 100)
    out["kr"].update(next=len(move), hit=sum(m > 0 for m in move), gain=round(sum(move) / len(move), 2) if move else None)
    return out


def signals(v):
    """다른 프로그램이 읽을 신호 목록. action은 새로 할 일이 아니라 그 종목의 지금 상태를 뜻한다. 여기서 주문하지 않는다"""
    out = []
    for kind, x in [(k, v[k]) for k in ("us", "kr") if v.get(k)] + [("stock", x) for x in v["stocks"] if x.get("views")]:
        out.append({"strategy": "briefing_view", "symbol": x["sym"], "name": x["name"], "kind": "index" if kind != "stock" else "stock", "bar": x["bar"],
                    "side": x["side"], "action": {"LONG": "BUY", "SHORT": "SELL"}.get(x["side"], "HOLD"), "score": x["score"], "price": x["px"],
                    "stop": x.get("stop"), "target": x.get("target"), "edge": TESTED[kind]["ok"] and x["side"] == "LONG",  # edge: 지난 시세에서 우연보다 나았나 (숏은 나은 적이 없음)
                    "reasons": ["%s %s" % (NAMES[r["k"]][0], "롱" if r["v"] > 0 else "숏") for r in x["views"] if r["v"] and r["w"]]})
    return out


if __name__ == "__main__":
    import market
    if "fill" in sys.argv:
        print("받은 일봉:", market.view_bars())
    v_ = view(market.load_watch())
    if "json" in sys.argv:
        print(json.dumps(signals(v_), ensure_ascii=False, indent=1))
    else:
        for x_ in [v_[k] for k in ("us", "kr") if v_.get(k)] + [x for x in v_["stocks"] if x.get("views")]:
            print("%-12s %s 기준 %-5s %+4d  깨지는 가격 %s · 목표 %s" % (x_["name"], x_["bar"], x_["side"], x_["score"], x_.get("stop"), x_.get("target")))
