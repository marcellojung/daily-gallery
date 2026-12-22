"""국내 지수선물 시세(코스피200·코스닥150): 주간(08:45~15:45)과 KRX 야간(18:00~다음 날 06:00). 한투 조회 전용.

심볼: KF-K200 / KF-KQ150 = 주간, KN-K200 / KN-KQ150 = 야간. 야간의 기준값(pc)은 그날 주간 종가.
야간은 같은 종목코드에 시장 구분만 CM으로 부른다(2026-12-22 야간장에서 확인). 끝난 장은 data/kis-futures.json에 두고 다시 부르지 않는다.
"""
import os
import time
from datetime import datetime, timedelta

import kis
from common import DATA_DIR, KST, load_json, now_kst, save_json

BASE = "/uapi/domestic-futureoption/v1/quotations/"
CACHE = os.path.join(DATA_DIR, "kis-futures.json")
PRODUCTS = [("K200", "", "코스피200"), ("KQ150", "KQI", "코스닥150")]
SYMBOLS = [["KN-" + p, n + " 야간선물"] for p, _c, n in PRODUCTS] + [["KF-" + p, n + " 선물"] for p, _c, n in PRODUCTS]
num = kis._num


def _at(day, hh, mm=0):
    return int(datetime(day.year, day.month, day.day, hh, mm, tzinfo=KST).timestamp())


def day_session(now):
    """가장 최근 주간 장 (시작, 끝, 상태)"""
    d = now.date()
    while d.weekday() >= 5 or _at(d, 8, 30) > now.timestamp():
        d -= timedelta(days=1)
    s, e, t = _at(d, 8, 45), _at(d, 15, 45), now.timestamp()
    return s, e, "pre" if t < s else "open" if t < e else "closed"


def night_session(now):
    """가장 최근 야간 장 (시작, 끝, 상태). 평일 18:00에 열려 다음 날 06:00에 닫힘"""
    d = now.date()
    while d.weekday() >= 5 or _at(d, 18) > now.timestamp():
        d -= timedelta(days=1)
    s = _at(d, 18)
    return s, s + 12 * 3600, "open" if now.timestamp() < s + 12 * 3600 else "closed"


def _epochs(rows):
    """분봉 행 → 오래된 것부터 봉. 자정 뒤 시각이 24시 이상이거나 날짜가 안 넘어간 채 와도 순서로 바로잡는다"""
    out, prev = [], 0
    for r in reversed(rows):
        hh = str(r.get("stck_cntg_hour") or "").zfill(6)
        try:
            d = datetime.strptime(str(r.get("stck_bsop_date")), "%Y%m%d").replace(tzinfo=KST)
            t = int(d.timestamp()) + int(hh[:2]) * 3600 + int(hh[2:4]) * 60
        except ValueError:
            continue
        if t < prev:
            t += 86400
        b = kis._bar(t, r.get("futs_oprc"), r.get("futs_hgpr"), r.get("futs_lwpr"), r.get("futs_prpr"))
        if b and b[4] > 0:
            out.append(b)
            prev = t
    return out


def minutes(k, div, code, start, end, now):
    """5분봉 (한 번에 102개 = 8시간 반, 야간은 두 번)"""
    got, cur = {}, now.strftime("%Y%m%d%H%M%S")
    for _ in range(3):
        d, _c = k.get(BASE + "inquire-time-fuopchartprice", "FHKIF03020200",
                      {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_HOUR_CLS_CODE": "300", "FID_PW_DATA_INCU_YN": "Y",
                       "FID_FAKE_TICK_INCU_YN": "N", "FID_INPUT_DATE_1": cur[:8], "FID_INPUT_HOUR_1": cur[8:]})
        rows = d.get("output2") or []
        bars = _epochs(rows)
        for b in bars:
            got[b[0]] = b
        nxt = (str(rows[-1].get("stck_bsop_date")) + str(rows[-1].get("stck_cntg_hour")).zfill(6)) if rows else ""
        if not bars or bars[0][0] <= start or nxt == cur:
            break
        cur = nxt
    return [got[t] for t in sorted(got) if start <= t <= end + 300]


def daily(k, div, code, days=45):
    n = now_kst()
    d, _ = k.get(BASE + "inquire-daily-fuopchartprice", "FHKIF03020100",
                 {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": (n - timedelta(days=days)).strftime("%Y%m%d"),
                  "FID_INPUT_DATE_2": n.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"})
    out = [kis._bar(kis._epoch_kst(r.get("stck_bsop_date"), "154500"), r.get("futs_oprc"), r.get("futs_hgpr"), r.get("futs_lwpr"), r.get("futs_prpr"))
           for r in (d.get("output2") or []) if r.get("stck_bsop_date")]
    return sorted(b for b in out if b and b[4] > 0)


def _board(k, cls):
    d, _ = k.get(BASE + "display-board-futures", "FHPIF05030200",
                 {"FID_COND_MRKT_DIV_CODE": "F", "FID_COND_SCR_DIV_CODE": "20503", "FID_COND_MRKT_CLS_CODE": cls})
    rows = [r for r in (d.get("output") or []) if r.get("futs_shrn_iscd") and num(r.get("hts_rmnn_dynu")) is not None
            and "SP" not in str(r.get("hts_kor_isnm")) and "스프레드" not in str(r.get("hts_kor_isnm"))]
    return sorted(rows, key=lambda r: num(r["hts_rmnn_dynu"]))


def _make(sym, name, p, pc, ses, bars, **kw):
    s, e, st = ses
    q = kis._q(sym, p, pc, st=st, yn=name, ex="KRX 야간" if sym.startswith("KN") else "KRX 파생", rs=s, re=e,
               sp=[b[4] for b in bars], **kw)
    q["sx"] = [round(min(1.0, max(0.0, (b[0] - s) / float(e - s))), 4) for b in bars] or None
    if st == "closed":
        q["t"] = e
    return q


def _day(k, sym, name, row, now):
    ses = day_session(now)
    p, ch = num(row.get("futs_prpr")), kis._signed(row.get("futs_prdy_vrss"), row.get("prdy_vrss_sign"))
    if not p or ch is None:
        raise kis.KisError("주간 선물 값 없음")
    code = row["futs_shrn_iscd"]
    bars = minutes(k, "F", code, ses[0], ses[1], now) if ses[2] != "pre" else []
    q = _make(sym, name, p, p - ch, ses, bars, hi=num(row.get("futs_hgpr")), lo=num(row.get("futs_lwpr")), vol=num(row.get("acml_vol")))
    exp = num(row.get("futs_antc_cnpr"))
    if exp and ses[2] == "pre":  # 08:30~08:45 동시호가 예상 체결가
        q["exp"], q["expp"] = exp, kis._signed(row.get("antc_cntg_prdy_ctrt"), row.get("antc_cntg_vrss_sign"))
    if ses[2] == "open" and not bars and now.timestamp() > ses[0] + 600:  # 휴장일
        q["st"] = "closed"
    q["code"] = code
    return q


def _night(k, sym, name, rows, now):
    ses, last = night_session(now), "야간 값 없음"
    for row in rows[:2]:  # 만기 날 밤에는 다음 월물
        code = row["futs_shrn_iscd"]
        try:
            bars = minutes(k, "CM", code, ses[0], ses[1], now)
            if not bars:
                continue
            day = datetime.fromtimestamp(ses[0], KST).strftime("%Y%m%d")
            base = [b[4] for b in daily(k, "F", code, 10) if datetime.fromtimestamp(b[0], KST).strftime("%Y%m%d") == day]
            if not base:
                continue
            q = _make(sym, name, bars[-1][4], base[0], ses, bars, hi=max(b[2] for b in bars), lo=min(b[3] for b in bars))
            if ses[2] == "open":
                d, _ = k.get(BASE + "inquire-price", "FHMIF10000000", {"FID_COND_MRKT_DIV_CODE": "CM", "FID_INPUT_ISCD": code})
                o = d.get("output1") or {}
                p = num(o.get("futs_prpr"))
                if p:
                    q = _make(sym, name, p, base[0], ses, bars, hi=num(o.get("futs_hgpr")), lo=num(o.get("futs_lwpr")), vol=num(o.get("acml_vol")))
            q["bn"], q["code"] = "주간", code
            return q
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
    raise kis.KisError(last)


def quotes(k):
    """→ ({심볼: 시세}, {심볼: 오류}). 못 받으면 지난 값을 stale로"""
    now, out, errs = now_kst(), {}, {}
    cache = load_json(CACHE, {}) or {}
    for pid, cls, name in PRODUCTS:
        jobs = {"KF-" + pid: (day_session(now), lambda s, n, r: _day(k, s, n, r[0], now), name + " 선물"),
                "KN-" + pid: (night_session(now), lambda s, n, r: _night(k, s, n, r, now), name + " 야간선물")}
        rows = None
        for sym, (ses, fn, nm) in jobs.items():
            c = cache.get(sym) or {}
            if c.get("final") == ses[0]:
                out[sym] = c["q"]
                continue
            try:
                if rows is None:
                    rows = _board(k, cls)
                    if not rows:
                        raise kis.KisError("선물 전광판 자료 없음")
                q = fn(sym, nm, rows)
                out[sym] = q
                # 장이 끝나고 5분 뒤 받은 값이면 그 장은 더 안 부름
                cache[sym] = {"q": q, "final": ses[0] if ses[2] == "closed" and time.time() > ses[1] + 300 else 0}
            except Exception as e:  # noqa: BLE001
                errs[sym] = str(e)[:140]
                if c.get("q"):
                    out[sym] = dict(c["q"], stale=True, st="closed")
    save_json(CACHE, cache)
    return out, errs


def chart(k, sym, rng):
    """상세 창: 1일 = 그 장 5분봉, 1주·1달 = 일봉"""
    q = ((load_json(CACHE, {}) or {}).get(sym) or {}).get("q") or {}
    if not q.get("code"):
        return None, None
    div = "CM" if sym.startswith("KN") else "F"
    if rng == "1d":
        return minutes(k, div, q["code"], q["rs"], q["re"], now_kst()), "5m"
    return daily(k, div, q["code"])[-6 if rng == "1w" else -23:], "1d"
