"""미국 재무부 일별 국채 금리(공식, 키 없음): 한투에 없는 2년·5년물. 하루 한 번(미국 장 마감 뒤) 바뀐다."""
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import kis
from common import DATA_DIR, KST, load_json, now_kst, save_json

URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month=%s"
CACHE = os.path.join(DATA_DIR, "us-treasury.json")
WANT = {"UST2Y": ("BC_2YEAR", "미국 국채 2년물"), "UST5Y": ("BC_5YEAR", "미국 국채 5년물")}
EVERY, RETRY = 3 * 3600, 900


def parse(text):
    out = {}
    for pr in ET.fromstring(text).iter():
        if not pr.tag.endswith("}properties"):
            continue
        r = {c.tag.split("}")[-1]: (c.text or "").strip() for c in pr}
        day = r.get("NEW_DATE", "")[:10]
        v = {s: kis._num(r.get(col)) for s, (col, _n) in WANT.items()}
        if len(day) == 10 and all(x for x in v.values()):
            out[day] = v
    return out


def _rows(curl):
    """날짜별 금리 (이번 달 + 지난달). 3시간마다, 실패하면 15분 뒤 다시. → (행, 오류)"""
    c = load_json(CACHE, {}) or {}
    rows, err = c.get("rows") or {}, c.get("error") or ""
    if time.time() < c.get("next", 0):
        return rows, err
    now, got, err = now_kst(), {}, ""
    for m in (now.replace(day=1) - timedelta(days=1), now):
        try:
            got.update(parse(curl(URL % m.strftime("%Y%m"), 15)))
        except Exception as e:  # noqa: BLE001
            err = "미국 재무부: %s" % str(e)[:100]
    if got:
        rows = dict(rows, **got)
        rows = {d: rows[d] for d in sorted(rows)[-45:]}
    save_json(CACHE, {"rows": rows, "error": err, "next": time.time() + (RETRY if err else EVERY)})
    return rows, err


def _bars(rows, sym):
    return [(int(datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=KST).timestamp()) + 7 * 3600 + 86400, rows[d][sym]) for d in sorted(rows)]


def quotes(curl):
    rows, err = _rows(curl)
    out, errs = {}, {}
    days = sorted(rows)
    fresh = days and (now_kst().date() - datetime.strptime(days[-1], "%Y-%m-%d").date()).days <= 7
    for s, (_c, name) in WANT.items():
        if not fresh or len(days) < 2:
            errs[s] = err or "미국 재무부 자료 없음"
            continue
        b = _bars(rows, s)
        q = kis._q(s, b[-1][1], b[-2][1], yn=name, ex="미국 재무부", sp=[x[1] for x in b[-20:]], sk="d", t=b[-1][0])
        q["src"], q["asof"] = "ust", days[-1]
        out[s] = q
    return out, errs


def chart(sym, rng):
    b = _bars((load_json(CACHE, {}) or {}).get("rows") or {}, sym)
    if rng == "1d" or len(b) < 2:
        return None, None
    return [(t, v, v, v, v) for t, v in b[-6 if rng == "1w" else -23:]], "1d"
