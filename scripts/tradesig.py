"""투자 탭 '매매 신호': 관심종목의 일봉으로 조건에 맞는 종목을 찾아 보여 준다. 주문은 하지 않는다.

- 계산식은 자동매매(only/trader, kis-autotrader)의 일봉 전략 세 가지를 그대로 옮긴 것
    daily_120_support  120일선 지지 : 오르던 120일선까지 처음 조정받아 지지
    ichimoku_entry     일목구름 진입 : 종가가 구름 아래에서 구름 안으로
    volume_breakout    거래량 돌파   : 20일 고가 돌파 + 거래량 1.5배 + 정배열 + RSI 50~75
- 대상: 관심종목의 국내·해외 주식과 가상자산. 처음엔 종목마다 1년 치쯤 받고, 그 뒤엔 장중 30분마다·마감 뒤 한 번.
- 저장: data/market.db 의 sig_bars(거래량 있는 일봉)·sig_at(받은 기록). 한 달 차트용 bars 표와는 따로 둔다.
- 장중 신호는 오늘 봉이 아직 바뀌는 중이라 종가까지 가면서 사라질 수 있다(live).
- 신호 성적표: 지난 3년 일봉에서 신호가 난 날을 모두 찾아 5·20거래일 뒤 등락을 '아무 날에 샀을 때'와 견준다(score).
  옛 일봉은 시세를 갱신할 때마다 조금씩 거슬러 받는다(backfill, 기록은 sig_hist). 계산한 값은 data/signal-score.json 에 두고 하루에 한 번만 새로 한다.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta

import kis
import marketdb
from common import DATA_DIR, KST, load_json, now_kst, save_json

NEED = 150          # 신호 계산에 필요한 최소 일봉 수 (120일선 + 일목구름)
WANT = 230          # 모아 두려는 일봉 수
LOOK = 20           # 지난 신호를 보여 줄 거래일 수
SUPPORT_TOL = .03   # 120일선에 닿은 것으로 볼 폭
MIN_PULLBACK = .10  # 최근 60일 고점에서 이만큼 내려와야 '조정'
LIVE_EVERY, RETRY, IDLE_EVERY, BUDGET = 1800, 1800, 6 * 3600, 5.0
HIST = 750          # 성적표에 쓸 일봉 수 (약 3년)
HOLD = (5, 20)      # 신호 뒤 며칠째 종가를 볼지 (거래일)
SCORES, SCORE_VER, SCORE_BUDGET = os.path.join(DATA_DIR, "signal-score.json"), 1, 1.5
STRATEGIES = {
    "daily_120_support": ("120일선 지지", "오르는 120일선까지 처음 조정받아 지지하는 모습"),
    "ichimoku_entry": ("구름 진입", "종가가 일목구름 아래에서 구름 안으로 들어옴"),
    "volume_breakout": ("거래량 돌파", "20일 고가를 평소 1.5배 넘는 거래량으로 돌파 (정배열, RSI 50~75)"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS sig_bars (sym TEXT NOT NULL, d TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (sym, d));
CREATE TABLE IF NOT EXISTS sig_at (sym TEXT PRIMARY KEY, at REAL, err TEXT, live INTEGER, done INTEGER);
CREATE TABLE IF NOT EXISTS sig_hist (sym TEXT PRIMARY KEY, done INTEGER, at REAL, err TEXT);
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


def _pager(k, curl, excd, s):
    """종목 → page(끝 날짜). 아직 받을 수 없으면 None"""
    if _COIN(s):
        return lambda end: _page_coin(curl, s, end)
    if k and _KR(s):
        return lambda end: _page_kr(k, s[:6], end)
    if k and isinstance(excd.get(s), list):  # 거래소를 모르면 시세를 한 번 받은 뒤
        return lambda end: _page_us(k, excd[s], end)
    return None


def fill(k, curl, excd, syms):
    """때가 된 종목의 일봉을 받는다. k: 한투(없으면 None), excd: {미국 심볼: [거래소, 코드]}. (받은 수, {종목: 이유})"""
    c, t0, got, bad = _db(), time.time(), 0, {}
    try:
        recs = {r[0]: r[1:] for r in c.execute("SELECT sym, at, err, live, done FROM sig_at")}
        todo = sorted((s for s in syms if _due(s, recs.get(s))), key=lambda s: (recs.get(s) or (0,))[0] or 0)
        for s in todo:
            if time.time() - t0 > BUDGET:
                break  # 다음 갱신 때 이어서
            page = _pager(k, curl, excd, s)
            if not page:
                continue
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
                        c.execute("DELETE FROM sig_hist WHERE sym=?", (s,))  # 옛 일봉도 새 기준 가격으로 다시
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


def backfill(k, curl, excd, syms, budget=BUDGET):
    """성적표용 옛 일봉을 거슬러 받는다. 한 번에 budget초까지만 하고 다음 갱신 때 이어서. (받은 봉 수, {종목: 이유})"""
    c, t0, got, bad = _db(), time.time(), 0, {}
    try:
        ready = set(r[0] for r in c.execute("SELECT sym FROM sig_at WHERE done=1"))
        hist = {r[0]: r[1:] for r in c.execute("SELECT sym, done, at, err FROM sig_hist")}
        for s in syms:
            done, at, err = hist.get(s) or (0, 0, "")
            page = _pager(k, curl, excd, s) if s in ready and not done and not (err and time.time() - at < RETRY) else None
            if not page:
                continue
            err = ""
            while not done and not err and time.time() - t0 < budget:
                n, first = c.execute("SELECT COUNT(*), MIN(d) FROM sig_bars WHERE sym=?", (s,)).fetchone()
                try:
                    rows = [] if n >= HIST else [r for r in page(datetime.strptime(first, "%Y%m%d").replace(tzinfo=KST) - timedelta(days=1)) if r and r[0] < first]
                except Exception as e:  # noqa: BLE001
                    err = bad[s] = str(e)[:140] or "실패"
                    break
                c.executemany("INSERT OR IGNORE INTO sig_bars VALUES (?,?,?,?,?,?,?)", [(s,) + r for r in rows])
                got += len(rows)
                done = int(not rows)  # 다 모았거나 더 옛날 자료가 없음
                c.commit()
            c.execute("INSERT OR REPLACE INTO sig_hist VALUES (?,?,?,?)", (s, done, time.time(), err))
            c.commit()
            if "429" in err or time.time() - t0 >= budget:
                break
        return got, bad
    finally:
        c.close()


# ---------------------------------------------------------------- 신호 성적
def score(rows):
    """마감된 일봉 → 신호마다 며칠 뒤 등락의 합. 화면에서 여러 종목을 더해 평균을 낸다.
    {"from", "to", "base": 아무 날, "sig": {신호: 값}}, 값 = {"n": 횟수, "5"·"20": [센 횟수, 등락(%) 합, 오른 횟수], "t": [목표가 있던 횟수, 20일 안에 닿은 횟수]}"""
    n = len(rows)
    if n < NEED + HOLD[0]:
        return None
    new = lambda: dict({str(h): [0, 0.0, 0] for h in HOLD}, n=0, t=[0, 0])  # noqa: E731
    base, sig = new(), {code: new() for code in STRATEGIES}

    def add(x, i):
        x["n"] += 1
        for h in HOLD:
            if i + h < n:
                r, a = (rows[i + h]["c"] / rows[i]["c"] - 1) * 100, x[str(h)]
                a[0], a[1], a[2] = a[0] + 1, a[1] + r, a[2] + (r > 0)
    for i in range(NEED - 1, n):
        add(base, i)
        for g in evaluate(rows[i - NEED + 1:i + 1]):  # 신호는 최근 NEED일만 보고 정해진다
            x = sig[g["code"]]
            add(x, i)
            if g["target"] and i + HOLD[-1] < n:
                x["t"][0] += 1
                x["t"][1] += max(r["h"] for r in rows[i + 1:i + HOLD[-1] + 1]) >= g["target"]
    for x in [base] + list(sig.values()):
        for h in HOLD:
            x[str(h)][1] = round(x[str(h)][1], 3)
    return {"from": rows[NEED - 1]["d"], "to": rows[-1]["d"], "base": base, "sig": sig}


def scores(c, syms):
    """{종목: score()}. 오늘 봉은 빼고 센다. 일봉이 그대로면 저장해 둔 값을 쓰고, 오래 걸리면 나머지는 다음 갱신 때"""
    old, t0 = load_json(SCORES, {}) or {}, time.time()
    out, new = {}, {}
    for s in syms:
        today, x = _today(s), old.get(s) or {}
        n, a, b, total = c.execute("SELECT COUNT(*), MIN(d), MAX(d), TOTAL(c) FROM sig_bars WHERE sym=? AND d<?", (s, today)).fetchone()
        mark = "%d|%d|%s|%s|%.6g" % (SCORE_VER, n, a, b, total)
        if x.get("mark") != mark and time.time() - t0 < SCORE_BUDGET:
            x = {"mark": mark, "v": score([dict(zip("dohlcv", r)) for r in
                                            c.execute("SELECT d,o,h,l,c,v FROM sig_bars WHERE sym=? AND d<? ORDER BY d", (s, today))])}
        new[s] = x
        if x.get("v"):
            out[s] = x["v"]
    if new != {s: old[s] for s in new if s in old}:
        save_json(SCORES, new)
    return out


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
    """{"names": 전략 이름·설명, "need", "items": {종목: analyze() 또는 {"err"}, 성적은 "score"}}"""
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
        for s, x in scores(c, [s for s in syms if s in items]).items():
            items[s]["score"] = x
    finally:
        c.close()
    return {"names": STRATEGIES, "need": NEED, "items": items}


def targets(watch):
    """신호를 볼 종목: 관심종목의 국내·해외·가상자산 (지수·환율·선물은 뺌)"""
    out = [x["symbol"] for x in watch.get("kr", []) if _KR(x["symbol"])]
    out += [x["symbol"] for x in watch.get("us", []) if re.match(r"^[A-Z][A-Z0-9.\-]{0,9}$", x["symbol"])]
    out += [x["symbol"] for x in watch.get("cr", []) if _COIN(x["symbol"])]
    return list(dict.fromkeys(out))
