"""'신호' 차트의 30분·1시간 봉과, 일봉 끝에 흐리게 얹는 오늘 봉. 보기만 하는 자료이고, 롱·숏 판단(viewsig)은 지금처럼 끝난 일봉으로만 한다.

- 저장: data/market.db 의 half(30분봉), mins(1분봉, 며칠만), min_gap(못 받은 사이), half_at(받은 때·거슬러 간 자리)
- 나스닥 선물: 한투가 최근 102분의 1분봉만 준다(10분 늦음). 시세를 새로 받을 때마다(market.py), 그리고 30분마다(update.py) 이어 붙인다.
  맥이 꺼져 있던 사이는 비고, 그 사이에 걸친 봉은 고가·저가가 틀릴 수 있어 아예 보여 주지 않는다.
- QQQ·미국 종목: 한 달치 30분봉을 거슬러 받는다. 장 앞뒤 거래(현지 04~20시)까지만 쓰고 야간 거래는 뺀다:
  한투의 현지 21~24시 봉은 날에 따라 고가·저가가 크게 틀리게 온다(2026-12에 QQQ·엔비디아로 확인). 코스피: 최근 7일쯤의 30분봉. 국내 종목: 하루씩 1분봉.
- 화면 요청: 앱 → admin.py op "intra" {sym}. 보고 있는 동안 1분마다 부른다. 옛날 봉은 부를 때마다 조금씩 더 채운다.
- 오늘 봉: admin.py op "today" {sym}. 저장하지 않는다. 지수·선물·국내 종목은 판단에 쓰는 일봉과 같은 자료의 마지막 줄,
  미국 종목은 본장 30분봉을 합친 것(한투 일봉은 본장 전에 야간 거래가 섞여 온다. 거래량은 절반쯤만 잡혀서 뺀다).
- 시각은 모두 봉이 시작한 때(한국 시간).

쓰는 법: python3 scripts/intraday.py NQ=F      # 받은 봉을 글로
"""
import re
import sys
import time
from datetime import datetime, timedelta

import kis
import marketdb
import viewsig
from common import KST, load_json, now_kst, settings
from tradesig import sma

BIN = 1800
FRESH = 45            # 이 안에 다시 부르면 받아 둔 것을 그대로 준다(초)
MOST = 1100           # 화면에 보내는 봉 수
WARM = 160            # 120봉 평균과 구름을 첫 봉부터 그리려고 더 읽는 봉 수
KEEP_MIN = 3 * 86400  # 1분봉을 남기는 기간
DELAY = {"NQ=F": 10}  # 몇 분 늦은 시세인가
FUT = ("NQ=F",)
KR_DAYS, KR_FIRST, KR_MORE, US_PAGES = 45, 8, 6, 4  # 국내 종목: 모을 거래일, 처음에 받을 날, 한 번에 더 받을 날 / 미국: 한 번에 더 받을 쪽(120봉)
SCHEMA = """
CREATE TABLE IF NOT EXISTS mins (sym TEXT NOT NULL, t INTEGER NOT NULL, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (sym, t)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS half (sym TEXT NOT NULL, t INTEGER NOT NULL, o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (sym, t)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS min_gap (sym TEXT NOT NULL, a INTEGER NOT NULL, b INTEGER NOT NULL, PRIMARY KEY (sym, b)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS half_at (sym TEXT PRIMARY KEY, at REAL, back TEXT);
"""
KR = re.compile(r"^\d{6}\.(KS|KQ)$").match
US = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$").match


def _db():
    c = marketdb.connect()
    c.executescript(SCHEMA)
    return c


def _t(ymd, hms):
    return kis._epoch_kst(ymd, str(hms or "").zfill(6))


def _row(t, o, h, l, c, v):
    b = kis._bar(t, o, h, l, c)
    return b and b + (kis._num(v) or 0,)


def bucket(rows, sec):
    """시작 시각이 sec초 칸에 드는 봉끼리 묶는다"""
    out = {}
    for t, o, h, l, c, v in sorted(rows):
        k = t - t % sec
        b = out.get(k)
        out[k] = (k, o, h, l, c, v) if b is None else (k, b[1], max(b[2], h), min(b[3], l), c, b[5] + v)
    return [out[k] for k in sorted(out)]


def _put(c, table, sym, rows):
    c.executemany("INSERT OR REPLACE INTO %s VALUES (?,?,?,?,?,?,?)" % table, [(sym,) + tuple(r) for r in rows])


# ---------------------------------------------------------------- 받기
def futures(rows):
    """한투 해외지수 분봉 → 1분봉"""
    out = [_row(_t(r.get("stck_bsop_date"), r.get("stck_cntg_hour")), r.get("optn_oprc"), r.get("optn_hgpr"), r.get("optn_lwpr"), r.get("optn_prpr"), r.get("cntg_vol")) for r in rows or []]
    return sorted(b for b in out if b)


def stitch(c, sym, mins, now=None):
    """새 1분봉을 이어 붙이고, 닿은 30분봉을 다시 만든다. 앞의 것과 이어지지 않으면 그 사이를 못 받은 것으로 적는다"""
    if not mins:
        return 0
    last = c.execute("SELECT max(t) FROM mins WHERE sym=?", (sym,)).fetchone()[0]
    first = mins[0][0]
    if last is None:
        last = c.execute("SELECT max(t) FROM half WHERE sym=?", (sym,)).fetchone()[0]
    if last is None or first > last + 60:
        c.execute("INSERT OR REPLACE INTO min_gap VALUES (?,?,?)", (sym, last or 0, first))
    _put(c, "mins", sym, mins)
    start = first - first % BIN
    _put(c, "half", sym, bucket(c.execute("SELECT t,o,h,l,c,v FROM mins WHERE sym=? AND t>=?", (sym, start)).fetchall(), BIN))
    c.execute("DELETE FROM mins WHERE sym=? AND t<?", (sym, int(now or time.time()) - KEEP_MIN))
    return len(mins)


def _at(c, sym):
    return c.execute("SELECT at, back FROM half_at WHERE sym=?", (sym,)).fetchone() or (0, "")


def _mark(c, sym, back=None):
    c.execute("INSERT OR REPLACE INTO half_at VALUES (?,?,?)", (sym, time.time(), _at(c, sym)[1] if back is None else back))
    c.commit()


def keep(rows):
    """시세를 새로 받을 때 딸려 온 1분봉(kis.MINUTES)을 모은다. 한투를 더 부르지 않는다"""
    c = _db()
    try:
        for sym, rs in list(rows.items()):
            if stitch(c, sym, futures(rs)):
                _mark(c, sym)
    finally:
        c.close()


def _fill_fut(k, c, sym):
    code = kis.resolve_codes(kis.load_master())[sym][1]
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-indexchartprice", "FHKST03030200",
                 {"FID_COND_MRKT_DIV_CODE": "N", "FID_INPUT_ISCD": code, "FID_HOUR_CLS_CODE": "0", "FID_PW_DATA_INCU_YN": "Y"})
    if not stitch(c, sym, futures(d.get("output2"))):
        raise RuntimeError("분봉 자료 없음")
    _mark(c, sym)


def _regular(t):
    """국내 장: 15시 30분 동시호가는 마지막 30분봉에 넣는다"""
    return t - 60 if t is not None and (t + 9 * 3600) % 86400 == 15 * 3600 + 1800 else t


def _fill_index(k, c, sym):
    d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-time-indexchartprice", "FHKUP03500200",
                 {"FID_COND_MRKT_DIV_CODE": "U", "FID_ETC_CLS_CODE": "0", "FID_INPUT_ISCD": kis.KR_INDEX[sym], "FID_INPUT_HOUR_1": str(BIN), "FID_PW_DATA_INCU_YN": "Y"})
    rows = [_row(_regular(_t(r.get("stck_bsop_date"), r.get("stck_cntg_hour"))), r.get("bstp_nmix_oprc"), r.get("bstp_nmix_hgpr"), r.get("bstp_nmix_lwpr"), r.get("bstp_nmix_prpr"), r.get("cntg_vol"))
            for r in d.get("output2") or []]  # 시각이 999999·888888인 합계 줄은 _t가 거른다
    if not any(rows):
        raise RuntimeError("분봉 자료 없음")
    _put(c, "half", sym, bucket([b for b in rows if b], BIN))
    _mark(c, sym)


def _us_page(k, ex, key):
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-itemchartprice", "HHDFS76950200",
                 {"AUTH": "", "EXCD": ex[0], "SYMB": ex[1], "NMIN": "30", "PINC": "1", "NEXT": "1" if key else "", "NREC": "120", "FILL": "", "KEYB": key})
    rs = d.get("output2") or []
    rows = [_row(_t(r.get("kymd"), r.get("khms")), r.get("open"), r.get("high"), r.get("low"), r.get("last"), r.get("evol")) for r in rs if "040000" <= str(r.get("xhms") or "").zfill(6) < "200000"]
    more = str((d.get("output1") or {}).get("next") or "") == "1" and rs
    old = min((str(r["xymd"]) + str(r["xhms"]).zfill(6) for r in rs), default="")
    return sorted(b for b in rows if b), (datetime.strptime(old, "%Y%m%d%H%M%S") - timedelta(minutes=30)).strftime("%Y%m%d%H%M%S") if more else ""


def _fill_us(k, c, sym):
    ex = (load_json(kis.EXCD_FILE, {}) or {}).get(sym)
    if not isinstance(ex, list):
        kis.us_stocks(k, [sym])
        ex = (load_json(kis.EXCD_FILE, {}) or {}).get(sym)
    if not isinstance(ex, list):
        raise RuntimeError("한투에서 거래소를 찾지 못했어요")
    last, back, key = c.execute("SELECT max(t) FROM half WHERE sym=?", (sym,)).fetchone()[0], _at(c, sym)[1], ""
    for _ in range(12):  # 지난번에 받은 데까지
        rows, key = _us_page(k, ex, key)
        if not rows and not last:
            raise RuntimeError("분봉 자료 없음")
        _put(c, "half", sym, rows)
        if last is None or not key or (rows and rows[0][0] <= last):
            break
    if last is None:
        back = key or "끝"
    for _ in range(US_PAGES):  # 그보다 옛날을 조금씩
        if back == "끝":
            break
        rows, key = _us_page(k, ex, back)
        _put(c, "half", sym, rows)
        back = key or "끝"
    _mark(c, sym, back)


def _kr_day(k, code, day, since=""):
    """day까지의 마지막 거래일 하루치를 30분봉으로 → (그날, 봉). 자료가 없거나 그날이 since보다 앞이면 봉은 빈 목록"""
    got, cursor, ds = {}, "153000", None
    while True:
        d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice", "FHKST03010230",
                     {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code, "FID_INPUT_HOUR_1": cursor, "FID_INPUT_DATE_1": ds or day, "FID_PW_DATA_INCU_YN": "N", "FID_FAKE_TICK_INCU_YN": ""})
        rs = d.get("output2") or []
        ds = ds or max((str(r.get("stck_bsop_date") or "") for r in rs), default="") or None
        if not ds or ds < since:
            return ds, []
        new = {str(r.get("stck_cntg_hour")).zfill(6): r for r in rs if r.get("stck_bsop_date") == ds}
        new = {h: r for h, r in new.items() if "090000" <= h <= "153000" and h not in got}
        got.update(new)
        if not new or min(new) <= "090000":
            break
        cursor = (datetime.strptime(min(new), "%H%M%S") - timedelta(minutes=1)).strftime("%H%M%S")
    rows = [_row(_regular(_t(ds, h)), r.get("stck_oprc"), r.get("stck_hgpr"), r.get("stck_lwpr"), r.get("stck_prpr"), r.get("cntg_vol")) for h, r in got.items()]
    return ds, bucket([b for b in rows if b], BIN)


def _fill_kr(k, c, sym):
    code, (at, back), today = sym[:6], _at(c, sym), now_kst()
    seen = datetime.fromtimestamp(at, KST)
    known = (seen if seen.hour * 60 + seen.minute < 15 * 60 + 45 else seen + timedelta(days=1)).strftime("%Y%m%d") if back else ""  # 이날부터는 아직 덜 받았다
    day, n = today.strftime("%Y%m%d"), 0
    while n < (30 if known else KR_FIRST) and day >= known:
        ds, rows = _kr_day(k, code, day, known)
        if not rows:
            break
        _put(c, "half", sym, rows)
        day, n = (datetime.strptime(ds, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d"), n + 1
    if not known:
        if not n:
            raise RuntimeError("분봉 자료 없음")
        back = day
    elif back != "끝":
        for _ in range(KR_MORE):
            ds, rows = _kr_day(k, code, back)
            _put(c, "half", sym, rows)
            back = (datetime.strptime(ds, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d") if rows else "끝"
            if back == "끝":
                break
        if c.execute("SELECT count(DISTINCT (t + 32400) / 86400) FROM half WHERE sym=?", (sym,)).fetchone()[0] >= KR_DAYS:
            back = "끝"
    _mark(c, sym, back)


def fill(k, c, sym):
    if sym in FUT:
        _fill_fut(k, c, sym)
    elif sym in kis.KR_INDEX:
        _fill_index(k, c, sym)
    elif KR(sym):
        _fill_kr(k, c, sym)
    elif US(sym):
        _fill_us(k, c, sym)
    else:
        raise ValueError("분봉이 없는 종목이에요")


# ---------------------------------------------------------------- 화면 자료
OPEN, SHUT = 570, 960  # 미국 본장 09:30~16:00 (현지, 분)


def _ny(t):
    """그 시각의 뉴욕 (날짜, 요일, 0시부터 몇 분)"""
    from zoneinfo import ZoneInfo
    d = datetime.fromtimestamp(t, ZoneInfo("America/New_York"))
    return d.strftime("%Y%m%d"), d.weekday(), d.hour * 60 + d.minute


def _session(ts, sec):
    """미국 본장에 걸친 봉인가. 쉬는 날은 가리지 못한다"""
    return [1 if w < 5 and m + sec // 60 > OPEN and m < SHUT else 0 for _, w, m in map(_ny, ts)]


def series(rows, gaps, sec, us):
    """30분봉 → 화면이 그리는 모양 (viewproof.chart와 같은 이름). 못 받은 사이에 걸친 봉은 뺀다"""
    import viewproof
    bars = rows if sec == BIN else bucket(rows, sec)
    bars = [b for b in bars if not any(b[0] <= z - 60 and a + 60 < b[0] + sec for a, z in gaps)]
    if not bars:
        return None
    r, n = viewproof._r, min(MOST, len(bars))
    off, c = len(bars) - n, [b[4] for b in bars]
    t, k, a, b = viewproof.ichimoku([{"h": x[2], "l": x[3]} for x in bars])
    out = {"m": sec // 60, "d": [datetime.fromtimestamp(x[0], KST).strftime("%Y%m%d%H%M") for x in bars[off:]]}
    for i, key in enumerate("ohlcv", 1):
        out[key] = [r(x[i]) for x in bars[off:]]
    for key, line in (("t", t), ("k", k), ("a", a), ("b", b), ("m20", sma(c, 20)), ("m120", sma(c, 120))):
        out[key] = [r(x) for x in line[off:]]
    if us:
        out["r"] = _session([x[0] for x in bars[off:]], sec)
    out["ev"] = {"volume": {"panel": [{"name": "거래량", "unit": "", "v": [x or None for x in out["v"]], "s": [0] * n, "vol": 1}]}} if any(out["v"]) else {}
    return out


def view(c, sym):
    rows = c.execute("SELECT t,o,h,l,c,v FROM half WHERE sym=? ORDER BY t DESC LIMIT ?", (sym, 2 * (MOST + WARM))).fetchall()[::-1]
    if not rows:
        return None
    gaps = c.execute("SELECT a, b FROM min_gap WHERE sym=? AND b>=?", (sym, rows[0][0])).fetchall()
    us, at, back = sym in FUT or not (KR(sym) or sym in kis.KR_INDEX), *_at(c, sym)
    upto = c.execute("SELECT max(t) + 60 FROM mins WHERE sym=?", (sym,)).fetchone()[0]
    f = lambda t: datetime.fromtimestamp(t, KST).strftime("%Y%m%d%H%M")  # noqa: E731
    return {"sym": sym, "at": at, "upto": f(upto or at), "since": f(rows[0][0]), "delay": DELAY.get(sym, 0), "more": bool(back) and back != "끝",
            "s": {"30": series(rows, gaps, BIN, us), "60": series(rows, gaps, 2 * BIN, us)}}


def _broker():
    key, secret, _ = kis.credentials() if settings()["source_kis"] else ("", "", "")
    if not key:
        raise RuntimeError("한국투자증권 열쇠가 있어야 분봉을 받아요")
    kis.INTERVAL = max(settings()["kis_interval"], .12)  # 시세 갱신과 겹쳐도 초당 제한을 넘지 않게
    return kis.Kis(key, secret)


def handle(req):
    sym, err = str(req.get("sym") or ""), ""
    c = _db()
    try:
        at, back = _at(c, sym)
        if time.time() - at >= FRESH or (back and back != "끝"):
            try:
                fill(_broker(), c, sym)
            except Exception as e:  # noqa: BLE001
                c.rollback()
                err = str(e)[:140] or "분봉을 받지 못했어요"
        out = view(c, sym)
    finally:
        c.close()
    return {"ok": True, "intra": dict(out, error=err)} if out else {"ok": False, "error": err or "분봉 자료가 아직 없어요"}


def _today_us(sym, now):
    day, week, m = _ny(now.timestamp())
    if week > 4 or m < OPEN or day <= viewsig.closed_until(sym, now):
        return None
    c = _db()
    try:
        if time.time() - _at(c, sym)[0] >= FRESH:
            fill(_broker(), c, sym)
        days = {}
        for r in c.execute("SELECT t,o,h,l,c,v FROM half WHERE sym=? AND t>? ORDER BY t", (sym, now.timestamp() - 12 * 86400)):
            d, _, at = _ny(r[0])
            if OPEN <= at < SHUT:
                days.setdefault(d, []).append(r)
    finally:
        c.close()
    if day not in days or len(days) < 2:  # 쉬는 날
        return None
    b = bucket(days[day], 10 ** 10)[0]
    return {"d": day, "prev": sorted(days)[-2], "o": b[1], "h": b[2], "l": b[3], "c": b[4], "v": None, "live": m < SHUT}


def _today_other(sym, now):
    kr, hm = viewsig._kr(sym), now.strftime("%H%M")
    if kr and (now.weekday() > 4 or hm < "0900" or now.strftime("%Y%m%d") <= viewsig.closed_until(sym, now)):
        return None
    rows = viewsig.page(_broker(), sym, now)
    last = sorted(rows)[-2:]
    if len(last) < 2 or last[1] <= viewsig.closed_until(sym, now):
        return None
    return dict(zip("ohlcv", rows[last[1]]), d=last[1], prev=last[0], live=not kr or hm < "1530")


def today(req, now=None):
    """일봉 끝에 얹을, 아직 굳지 않은 봉 {d, prev: 바로 앞 봉의 날짜, o, h, l, c, v, upto, delay, live: 장이 열려 있나}. 장이 없으면 None"""
    sym, now = str(req.get("sym") or ""), now or now_kst()
    try:
        if not (sym in FUT or sym in kis.KR_INDEX or KR(sym) or US(sym)):
            raise ValueError("오늘 봉이 없는 종목이에요")
        b = (_today_other if sym in FUT or viewsig._kr(sym) else _today_us)(sym, now)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:140] or "오늘 봉을 받지 못했어요"}
    late = DELAY.get(sym, 0)
    return {"ok": True, "today": b and dict(b, sym=sym, delay=late, upto=(now - timedelta(minutes=late)).strftime("%Y%m%d%H%M"))}


def collect(online=lambda: True):
    """앱을 켜지 않은 동안에도 끊기지 않게 나스닥 선물과 코스피를 이어 받는다 (update.py가 30분마다). 못 받은 것만 글로"""
    if not settings()["source_kis"] or not kis.credentials()[0] or not online():
        return ""
    bad, c = [], _db()
    try:
        k = _broker()
        for s in FUT + ("^KS11",):
            if time.time() - _at(c, s)[0] < 600:
                continue
            try:
                fill(k, c, s)
            except Exception as e:  # noqa: BLE001
                c.rollback()
                bad.append("%s %s" % (s, str(e)[:80]))
    finally:
        c.close()
    return "분봉 못 받음: " + " · ".join(bad) if bad else ""


if __name__ == "__main__":
    r = handle({"sym": sys.argv[1] if len(sys.argv) > 1 else "NQ=F"})
    if not r["ok"]:
        sys.exit(r["error"])
    for step, s in r["intra"]["s"].items():
        print("%s분봉 %d개" % (step, len(s["d"]) if s else 0), "%s ~ %s, 마지막 종가 %s" % (s["d"][0], s["d"][-1], s["c"][-1]) if s else "")
    print("받은 때까지:", r["intra"]["upto"], "·", r["intra"]["error"] or "이상 없음")
