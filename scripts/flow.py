"""투자 탭 '외국인·기관 수급': 국내 종목과 코스피·코스닥의 투자자별 순매수 금액 (조회만)

- 한투 '종목별 투자자매매동향(일별)'(한 번에 30거래일)과 '시장별 투자자매매동향(일별)'(300거래일).
- 그날 값은 장이 끝난 뒤 나온다(한투 제한 15:40). 평일 15:45에 한 번, 시간외 거래까지 반영된 값으로 18:20에 한 번 더 받는다.
- 대상: 관심종목(국내)과 두 시장은 시세를 갱신할 때 미리, 다른 국내 종목은 종목 창을 열 때(admin.py op "flow").
- 저장: data/market.db 의 flow(억원)·flow_at(받은 기록). 기관에는 연기금이 들어 있고, 회사의 자사주 매입은 기타법인에 잡힌다.
"""
import re
import time
from datetime import datetime, timedelta

import common
import kis
import marketdb
from common import KST, now_kst

PATH = "/uapi/domestic-stock/v1/quotations/"
MARKETS = {"^KS11": ("0001", "KSP"), "^KQ11": ("1001", "KSQ")}
SLOTS = ("1820", "1545")  # 새 값이 나오는 때 (늦은 것부터)
SHOW, RETRY, BUDGET = 20, 1800, 4.0
WHO = ("frgn", "orgn", "fund", "prsn", "etc_corp")  # 외국인·기관·연기금·개인·기타법인
SCHEMA = """
CREATE TABLE IF NOT EXISTS flow (sym TEXT NOT NULL, d TEXT NOT NULL, c REAL, f REAL, o REAL, g REAL, p REAL, e REAL, PRIMARY KEY (sym, d));
CREATE TABLE IF NOT EXISTS flow_at (sym TEXT PRIMARY KEY, at REAL, err TEXT);
"""
_KR = re.compile(r"^\d{5}[0-9A-Z]\.(KS|KQ)$").match


def _db():
    c = marketdb.connect()
    c.executescript(SCHEMA)
    return c


def slot(now):
    """now까지 값이 마지막으로 새로 나온 때"""
    for back in range(8):
        day = now - timedelta(days=back)
        for hm in SLOTS if day.weekday() < 5 else ():
            t = datetime(day.year, day.month, day.day, int(hm[:2]), int(hm[2:]), tzinfo=KST)
            if t <= now:
                return t
    return now


def due(rec, now):
    if not rec:
        return True
    at, err = rec
    return now.timestamp() - at >= RETRY if err else at < slot(now).timestamp()


def end_day(now):
    """물어볼 마지막 날. 오늘 값은 장이 끝나야 나오므로 그 전에는 어제까지"""
    return (now if now.strftime("%H%M") >= SLOTS[-1] else now - timedelta(days=1)).strftime("%Y%m%d")


def parse(rows, end):
    """응답 → [(날짜, 종가, 외국인, 기관, 연기금, 개인, 기타법인)] 금액은 억원 (응답은 백만원)"""
    out = []
    for r in rows or []:
        d, v = str(r.get("stck_bsop_date") or ""), [kis._num(r.get(w + "_ntby_tr_pbmn")) for w in WHO]
        if re.match(r"^\d{8}$", d) and d <= end and any(v):  # 아직 집계 전이면 모두 0
            out.append((d, kis._num(r.get("stck_clpr") or r.get("bstp_nmix_prpr"))) + tuple(None if x is None else round(x / 100, 2) for x in v))
    return out


def fetch(k, sym, now):
    end = end_day(now)
    if sym in MARKETS:
        code, mk = MARKETS[sym]
        d, _ = k.get(PATH + "inquire-investor-daily-by-market", "FHPTJ04040000",
                     {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": end, "FID_INPUT_ISCD_1": mk,
                      "FID_INPUT_DATE_2": end, "FID_INPUT_ISCD_2": code})
        return parse(d.get("output"), end)
    d, _ = k.get(PATH + "investor-trade-by-stock-daily", "FHPTJ04160001",
                 {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": sym[:6], "FID_INPUT_DATE_1": end, "FID_ORG_ADJ_PRC": "", "FID_ETC_CLS_CODE": ""})
    return parse(d.get("output2"), end)


def _save(c, k, sym, now):
    """한 종목을 받아 저장. 문제가 있으면 이유"""
    err = ""
    try:
        rows = fetch(k, sym, now)
        c.executemany("INSERT OR REPLACE INTO flow VALUES (?,?,?,?,?,?,?,?)", [(sym,) + r for r in rows])
    except Exception as e:  # noqa: BLE001
        err = str(e)[:140] or "실패"
    c.execute("INSERT OR REPLACE INTO flow_at VALUES (?,?,?)", (sym, now.timestamp(), err))
    c.commit()
    return err


def fill(k, syms):
    """때가 된 것만 받는다. (받은 수, {종목: 이유})"""
    c, now, t0, got, bad = _db(), now_kst(), time.time(), 0, {}
    try:
        recs = {r[0]: r[1:] for r in c.execute("SELECT sym, at, err FROM flow_at")}
        for s in list(MARKETS) + [s for s in syms if _KR(s)]:
            if not due(recs.get(s), now):
                continue
            if time.time() - t0 > BUDGET:
                break  # 다음 갱신 때 이어서
            err = _save(c, k, s, now)
            if err:
                bad[s] = err
            else:
                got += 1
        return got, bad
    finally:
        c.close()


def _rows(c, sym):
    return [list(r) for r in c.execute("SELECT d, c, f, o, g, p, e FROM flow WHERE sym=? ORDER BY d DESC LIMIT ?", (sym, SHOW))][::-1]


def view(syms):
    """{종목: [[날짜, 종가, 외국인, 기관, 연기금, 개인, 기타법인]…]} 최근 SHOW일, 오래된 것부터"""
    c = _db()
    try:
        out = {s: _rows(c, s) for s in list(MARKETS) + [s for s in syms if _KR(s)]}
        return {s: r for s, r in out.items() if r}
    finally:
        c.close()


def handle(req):
    """종목 창: 저장된 것이 지난 값이면 새로 받아서"""
    sym = str(req.get("symbol") or "")
    if not _KR(sym):
        return {"ok": False, "error": "국내 종목만 볼 수 있어요"}
    c, now, err = _db(), now_kst(), ""
    try:
        if due(c.execute("SELECT at, err FROM flow_at WHERE sym=?", (sym,)).fetchone(), now):
            key, secret, _ = kis.credentials()
            err = _save(c, kis.Kis(key, secret), sym, now) if key and common.settings()["source_kis"] else "한국투자증권 키가 있어야 받을 수 있어요"
        return {"ok": True, "flow": _rows(c, sym), "err": err}
    finally:
        c.close()
