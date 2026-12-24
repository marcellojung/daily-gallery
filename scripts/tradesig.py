"""투자 탭 '매매 신호': 관심종목의 일봉으로 조건에 맞는 종목을 찾아 보여 준다. 주문은 하지 않는다.

- 계산식은 자동매매(only/trader, kis-autotrader)의 일봉 전략 세 가지를 그대로 옮긴 것
    daily_120_support  120일선 지지 : 오르던 120일선까지 처음 조정받아 지지
    ichimoku_entry     일목구름 진입 : 종가가 구름 아래에서 구름 안으로
    volume_breakout    거래량 돌파   : 20일 고가 돌파 + 거래량 1.5배 + 정배열 + RSI 50~75
- 대상: 관심종목의 국내·해외 주식과 가상자산. 처음엔 종목마다 1년 치쯤 받고, 그 뒤엔 장중 30분마다·마감 뒤 한 번.
- 저장: data/market.db 의 sig_bars(거래량 있는 일봉)·sig_at(받은 기록). 한 달 차트용 bars 표와는 따로 둔다.
- 장중 신호는 오늘 봉이 아직 바뀌는 중이라 종가까지 가면서 사라질 수 있다(live).
"""
import json
import re
import time
from datetime import datetime, timedelta

import kis
import marketdb
from common import KST, now_kst

NEED = 150          # 신호 계산에 필요한 최소 일봉 수 (120일선 + 일목구름)
WANT = 230          # 모아 두려는 일봉 수
LOOK = 20           # 지난 신호를 보여 줄 거래일 수
SUPPORT_TOL = .03   # 120일선에 닿은 것으로 볼 폭
MIN_PULLBACK = .10  # 최근 60일 고점에서 이만큼 내려와야 '조정'
LIVE_EVERY, RETRY, IDLE_EVERY, BUDGET = 1800, 1800, 6 * 3600, 5.0
STRATEGIES = {
    "daily_120_support": ("120일선 지지", "오르는 120일선까지 처음 조정받아 지지하는 모습"),
    "ichimoku_entry": ("구름 진입", "종가가 일목구름 아래에서 구름 안으로 들어옴"),
    "volume_breakout": ("거래량 돌파", "20일 고가를 평소 1.5배 넘는 거래량으로 돌파 (정배열, RSI 50~75)"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS sig_bars (sym TEXT NOT NULL, d TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (sym, d));
CREATE TABLE IF NOT EXISTS sig_at (sym TEXT PRIMARY KEY, at REAL, err TEXT, live INTEGER, done INTEGER);
"""
_KR = re.compile(r"^\d{6}\.(KS|KQ)$").match
_COIN = re.compile(r"^KRW-").match


# ---------------------------------------------------------------- 지표 (only/trader/app.py와 같은 식)
def sma(values, period):
    out, running = [None] * len(values), 0.0
    for i, v in enumerate(values):
        running += v
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out[i] = running / period
    return out


def rsi(values, period=14):
    if len(values) <= period:
        return None
    ch = [values[i] - values[i - 1] for i in range(len(values) - period, len(values))]
    gain, loss = sum(max(x, 0) for x in ch) / period, sum(max(-x, 0) for x in ch) / period
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


def cloud(rows, index=-1):
    """그날의 일목구름 (하단, 상단) — 26일 전 값으로 그린 선행스팬"""
    base = (index if index >= 0 else len(rows) + index) - 26
    if base < 51:
        return None

    def mid(n):
        w = rows[base - n + 1:base + 1]
        return (max(x["h"] for x in w) + min(x["l"] for x in w)) / 2
    a, b = (mid(9) + mid(26)) / 2, mid(52)
    return min(a, b), max(a, b)


def evaluate(rows):
    """일봉(오래된 것부터, 마지막이 판정하는 날) → [{"code", "target"}]. 자료가 모자라면 []"""
    if len(rows) < NEED:
        return []
    c, l, h, v = ([x[k] for x in rows] for k in "clhv")
    m20, m120 = sma(c, 20), sma(c, 120)
    now, prev, m = cloud(rows), cloud(rows, -2), m120[-1]
    out = []
    clear = all(l[i] > m120[i] * (1 + SUPPORT_TOL) for i in range(-11, -1) if m120[i] is not None)
    peak = max(h[-61:-1])
    pulled = (peak - c[-1]) / peak >= MIN_PULLBACK
    touch = l[-1] <= m * (1 + SUPPORT_TOL) and c[-1] >= m * (1 - SUPPORT_TOL)
    if clear and pulled and touch and m > m120[-11]:
        strong = c[-1] > m20[-1] and m20[-1] > m20[-6]
        target = (now[1] if strong else now[0]) if now else 0
        out.append({"code": "daily_120_support", "target": target if target > c[-1] else 0})
    if now and prev and c[-2] < prev[0] and now[0] <= c[-1] <= now[1]:
        out.append({"code": "ichimoku_entry", "target": now[1]})
    r = rsi(c)
    if (c[-1] > max(h[-21:-1]) and v[-1] >= sum(v[-21:-1]) / 20 * 1.5 and m20[-1] > m and m > m120[-6]
            and r is not None and 50 <= r <= 75):
        out.append({"code": "volume_breakout", "target": 0})
    return out


# ---------------------------------------------------------------- 일봉 받기
def _row(d, o, h, l, c, v):
    b = kis._bar(1, o, h, l, c)
    return (d, b[1], b[2], b[3], b[4], kis._num(v) or 0.0) if b and re.match(r"^\d{8}$", d or "") and b[4] > 0 else None


def _page_kr(k, code, end):
    d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice", "FHKST03010100",
                 {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": (end - timedelta(days=140)).strftime("%Y%m%d"),
                  "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
    return [_row(r.get("stck_bsop_date"), r.get("stck_oprc"), r.get("stck_hgpr"), r.get("stck_lwpr"), r.get("stck_clpr"), r.get("acml_vol"))
            for r in d.get("output2") or []]


def _page_us(k, ex, end):
    d, _ = k.get("/uapi/overseas-price/v1/quotations/dailyprice", "HHDFS76240000",
                 {"AUTH": "", "EXCD": ex[0], "SYMB": ex[1], "GUBN": "0", "BYMD": end.strftime("%Y%m%d"), "MODP": "1"})
    return [_row(r.get("xymd"), r.get("open"), r.get("high"), r.get("low"), r.get("clos"), r.get("tvol")) for r in d.get("output2") or []]


def _page_coin(curl, sym, end):
    url = "https://api.upbit.com/v1/candles/days?market=%s&count=200&to=%sT23:59:59Z" % (sym, end.strftime("%Y-%m-%d"))
    return [_row(str(r.get("candle_date_time_utc") or "")[:10].replace("-", ""), r.get("opening_price"), r.get("high_price"),
                 r.get("low_price"), r.get("trade_price"), r.get("candle_acc_trade_volume")) for r in json.loads(curl(url))]


def _not_open(sym, now=None):
    """아직 정규장이 열리지 않은 날짜(YYYYMMDD). 이날부터의 봉은 장전·주간거래 값이라 쓰지 않는다. 열렸으면 다음 날."""
    if _COIN(sym):
        return "99999999"
    now = now or (now_kst() if _KR(sym) else kis._et_now())
    opened = now.strftime("%H%M") >= ("0900" if _KR(sym) else "0930")
    return (now + timedelta(days=1 if opened else 0)).strftime("%Y%m%d")


def _pages(page, pages, before="99999999"):
    """page(끝 날짜)를 거슬러 올라가며 모은다 → ({날짜: 봉}, 더 옛날 자료가 없으면 True)"""
    out, end = {}, now_kst() + timedelta(days=1)
    for _ in range(pages):
        rows = {r[0]: r for r in page(end) if r and r[0] < before}
        new = set(rows) - set(out)
        if not new:
            return out, True
        out.update({d: rows[d] for d in new})
        end = datetime.strptime(min(new), "%Y%m%d").replace(tzinfo=KST) - timedelta(days=1)
        if len(out) >= WANT:
            return out, True
    return out, False


def _state(sym):
    return "open" if _COIN(sym) else kis.kr_state() if _KR(sym) else kis.us_state()


def _just_closed(sym):
    """정규장 마감 직후 10분 (종가·거래량이 아직 확정되지 않았을 수 있음)"""
    hm = (now_kst() if _KR(sym) else kis._et_now()).strftime("%H%M")
    return "1530" <= hm < "1540" if _KR(sym) else "1600" <= hm < "1610"


def _due(sym, rec):
    if not rec:
        return True
    at, err, live, _done = rec
    age = time.time() - (at or 0)
    if err:
        return age >= RETRY
    if _state(sym) == "open":
        return age >= LIVE_EVERY
    if live:  # 장중에 받은 봉이 남아 있음 → 마감 10분 뒤 확정된 값으로 한 번
        return not _just_closed(sym)
    return age >= IDLE_EVERY


def _db():
    c = marketdb.connect()
    c.executescript(SCHEMA)
    return c


def fill(k, curl, excd, syms):
    """때가 된 종목의 일봉을 받는다. k: 한투(없으면 None), excd: {미국 심볼: [거래소, 코드]}. (받은 수, {종목: 이유})"""
    c, t0, got, bad = _db(), time.time(), 0, {}
    try:
        recs = {r[0]: r[1:] for r in c.execute("SELECT sym, at, err, live, done FROM sig_at")}
        todo = sorted((s for s in syms if _due(s, recs.get(s))), key=lambda s: (recs.get(s) or (0,))[0] or 0)
        for s in todo:
            if time.time() - t0 > BUDGET:
                break  # 다음 갱신 때 이어서
            if _COIN(s):
                page = lambda end, s=s: _page_coin(curl, s, end)  # noqa: E731
            elif not k:
                continue
            elif _KR(s):
                page = lambda end, s=s: _page_kr(k, s[:6], end)  # noqa: E731
            elif isinstance(excd.get(s), list):
                page = lambda end, s=s: _page_us(k, excd[s], end)  # noqa: E731
            else:
                continue  # 거래소를 아직 모름 → 시세를 한 번 받은 뒤
            live, err, done = _state(s) == "open", "", (recs.get(s) or (0, "", 0, 0))[3] or 0
            try:
                rows = {}
                if done:  # 최근 것만 받고, 지난 값이 달라졌으면(액면분할·배당 수정주가) 처음부터 다시
                    rows, _ = _pages(page, 1, _not_open(s))
                    old = dict(c.execute("SELECT d, c FROM sig_bars WHERE sym=?", (s,)))
                    if any(d in old and abs(rows[d][4] / old[d] - 1) > .001 for d in sorted(rows)[:-2]):
                        done = 0
                if not done:
                    rows, done = _pages(page, 5, _not_open(s))
                    if rows:
                        c.execute("DELETE FROM sig_bars WHERE sym=?", (s,))
                if not rows:
                    raise RuntimeError("일봉 자료 없음")
                c.executemany("INSERT OR REPLACE INTO sig_bars VALUES (?,?,?,?,?,?,?)", [(s,) + r for r in rows.values()])
                got += 1
            except Exception as e:  # noqa: BLE001
                err = bad[s] = str(e)[:140] or "실패"
            c.execute("INSERT OR REPLACE INTO sig_at VALUES (?,?,?,?,?)", (s, time.time(), err, int(live), int(bool(done))))
            c.commit()
            if "429" in err:
                break
        return got, bad
    finally:
        c.close()


# ---------------------------------------------------------------- 화면용
def _today(sym):
    return (kis._et_now() if not (_KR(sym) or _COIN(sym)) else now_kst() - timedelta(hours=9 if _COIN(sym) else 0)).strftime("%Y%m%d")


def analyze(rows, live=False):
    """일봉 → 오늘 신호·지난 신호(LOOK일)와 지금 위치"""
    n, last = len(rows), rows[-1]
    out = {"n": n, "d": last["d"], "live": bool(live), "sig": []}
    if n < NEED:
        return out
    for i in range(max(NEED, n - LOOK + 1), n + 1):
        day = rows[i - 1]
        for s in evaluate(rows[:i]):
            out["sig"].insert(0, {"code": s["code"], "d": day["d"], "px": day["c"], "target": round(s["target"], 6), "now": i == n,
                                  "since": round((last["c"] / day["c"] - 1) * 100, 2)})
    c, cl = [x["c"] for x in rows], cloud(rows)
    m = sma(c, 120)[-1]
    r, av = rsi(c), sum(x["v"] for x in rows[-21:-1]) / 20
    out.update(ma=round((c[-1] / m - 1) * 100, 2), cloud=None if not cl else 1 if c[-1] > cl[1] else -1 if c[-1] < cl[0] else 0,
               rsi=None if r is None else round(r), vol=round(last["v"] / av, 2) if av else None)
    return out


def view(syms):
    """{"names": 전략 이름·설명, "need", "items": {종목: analyze() 또는 {"err"}}}"""
    c, items = _db(), {}
    try:
        errs = dict(c.execute("SELECT sym, err FROM sig_at"))
        for s in syms:
            rows = [dict(zip("dohlcv", r)) for r in
                    c.execute("SELECT d,o,h,l,c,v FROM sig_bars WHERE sym=? ORDER BY d DESC LIMIT ?", (s, WANT))][::-1]
            if rows:
                items[s] = analyze(rows, _state(s) == "open" and rows[-1]["d"] == _today(s))
            if errs.get(s):
                items.setdefault(s, {})["err"] = errs[s]
    finally:
        c.close()
    return {"names": STRATEGIES, "need": NEED, "items": items}


def targets(watch):
    """신호를 볼 종목: 관심종목의 국내·해외·가상자산 (지수·환율·선물은 뺌)"""
    out = [x["symbol"] for x in watch.get("kr", []) if _KR(x["symbol"])]
    out += [x["symbol"] for x in watch.get("us", []) if re.match(r"^[A-Z][A-Z0-9.\-]{0,9}$", x["symbol"])]
    out += [x["symbol"] for x in watch.get("cr", []) if _COIN(x["symbol"])]
    return list(dict.fromkeys(out))
