"""투자 탭 '경제지표' 화면: 하이엠 『흔들리지 않는 투자를 위한 경제지표 9』(9가지 + 보너스 영업이익)와 『경제지표 알고 갑시다』에서 다루는 지표.
두 책을 『알고 갑시다』 메모의 장 순서 하나로 합쳤다. 9가지는 카드의 no(책의 번호)로 표시하고, 겹치는 수출·실질금리는 9가지 쪽 카드만 쓴다.

출처(키 없이 받음): 한국은행 ECOS(해외 통계 포함) · 미국 재무부 · 미국 노동통계국(BLS) · 연준 · 뉴욕 연은 · 댈러스 연은(dallasfed.py) · 클리블랜드·애틀랜타 연은의 예측(fedcast.py) · CNN 공포·탐욕지수(feargreed.py), 영업이익은 분기 실적이 OpenDART(company.py, 키 필요), 올해 추정이 한투.
- ECOS는 공개 'sample' 키로 한 번에 10개씩 받는다. keys.env에 ECOS_API_KEY를 넣으면 한 번에 받는다.
- 기록: data/market.db 의 econ 표. 처음 한 번 3~4년 치, 그 뒤엔 최근 것만 EVERY마다. 2000년부터의 옛날 자료는 history()가 한 번만 채운다. 화면용: data/econ-data.js
- 책의 기준이라고 공개된 것(엔 105, 유가 80달러)만 '책 기준'으로 적고, 나머지 해석은 일반적으로 쓰는 읽는 법이다.
"""
import csv
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import common
import dallasfed
import fedcast
import feargreed
import kis
import marketdb
from common import DATA_DIR, now_kst

OUT_JS = os.path.join(DATA_DIR, "econ-data.js")
EVERY, RETRY = 6 * 3600, 1800
# 묶음마다 받는 간격. BLS는 키 없이 하루 25번까지, CNN은 하루 몇 번만
GROUP_EVERY = {"bls": 12 * 3600, "kis": 24 * 3600, "dal": 12 * 3600, "cnn": 3 * 3600, "est": 12 * 3600, "opq": 24 * 3600}
YEARS_M, YEARS_Q, YEARS_A = 4, 5, 12
SINCE = 1999  # 옛날 자료는 여기서부터 (1년 전 대비를 2000년부터 그릴 수 있게)
ECOS_FROM = {"permit": 2010, "m2_kr": 2003, "bei_kr": 2002, "ccsi": 2008, "kr10": 2000, "bsi": 2003}  # 통계가 이때 시작됨 → 빈 기간은 묻지 않는다
NEUTRAL_RATE, TARGET, NATURAL_UNEMP = 2.0, 2.0, 4.2   # 테일러 룰 가정: 실질 중립금리·물가 목표·자연실업률(연준 장기 전망 근처)

# id: (통계표, 주기, 항목들, 이름)
ECOS = {
    "exp": ("403Y001", "M", "*AA"), "exp_semi": ("403Y001", "M", "30911AA"), "permit": ("901Y037", "M", "I43AA/1"),
    "pop": ("901Y028", "A", "I35A"), "old": ("901Y028", "A", "I35D"), "birth": ("901Y028", "A", "I35E"),
    "copper": ("902Y003", "M", "040202"), "iron": ("902Y003", "M", "040205"), "wti": ("902Y003", "M", "010101"),
    "jpy": ("731Y005", "M", "0000002/0000100"), "krw": ("731Y004", "M", "0000001/0000100"),
    "gdp_us": ("902Y015", "Q", "USA"), "gdp_kr": ("902Y015", "Q", "KOR"), "rate_us": ("902Y006", "M", "US"),
    "rate_kr": ("722Y001", "M", "0101000"), "m2_kr": ("161Y006", "M", "BBHA00"), "cpi_kr": ("901Y009", "M", "0"),
    "kr10": ("721Y001", "M", "5050000"), "bei_kr": ("511Y003", "M", "FMB"), "gold": ("902Y003", "M", "040101"),
    "ccsi": ("511Y002", "M", "FME/99988"), "bsi": ("512Y013", "M", "99988/AX"),
}
BLS = {"cpi_us": "CUUR0000SA0", "core_us": "CUUR0000SA0L1E", "ppi_us": "WPUFD4", "unemp_us": "LNS14000000", "nfp_us": "CES0000000001"}
UST = {"daily_treasury_yield_curve": {"y3m": "BC_3MONTH", "y2": "BC_2YEAR", "y10": "BC_10YEAR"}, "daily_treasury_real_yield_curve": {"real10": "TC_10YEAR"}}
UST_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=%s&field_tdr_date_value%s=%s"
MTS_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_1?sort=-record_date&page%5Bsize%5D=60"
FIRMS = [("005930", "삼성전자"), ("000660", "SK하이닉스")]

_num = kis._num


# ---------------------------------------------------------------- 저장
def _db():
    c = marketdb.connect()
    c.execute("CREATE TABLE IF NOT EXISTS econ (sid TEXT NOT NULL, t TEXT NOT NULL, v REAL, PRIMARY KEY (sid, t))")
    return c


def _save(c, sid, rows):
    c.executemany("INSERT OR REPLACE INTO econ VALUES (?,?,?)", [(sid, t, v) for t, v in rows if v is not None])


def _load(c):
    out = {}
    for s, t, v in c.execute("SELECT sid, t, v FROM econ ORDER BY sid, t"):
        out.setdefault(s, []).append((t, v))
    return out


# ---------------------------------------------------------------- 받기
def ecos_key():
    import realestate
    return os.environ.get("ECOS_API_KEY") or realestate.keys().get("ECOS_API_KEY") or common.settings().get("ecos_api_key") or ""


def _periods(cyc, n, now):
    """최근 n개 기간 이름 (오래된 것부터)"""
    out = []
    for i in range(n):
        if cyc == "M":
            m = now.year * 12 + now.month - 1 - i
            out.append("%04d%02d" % (m // 12, m % 12 + 1))
        elif cyc == "Q":
            q = now.year * 4 + (now.month - 1) // 3 - i
            out.append("%04dQ%d" % (q // 4, q % 4 + 1))
        else:
            out.append(str(now.year - i))
    return out[::-1]


def fetch_ecos(curl, sid, full, key, now, n=None):
    stat, cyc, item = ECOS[sid]
    n = n or {"M": YEARS_M * 12, "Q": YEARS_Q * 4, "A": YEARS_A}[cyc] if full else 10
    ps = _periods(cyc, n, now)
    size = n if key else 10
    rows = {}
    for i in range(0, len(ps), size):
        w = ps[i:i + size]
        d = json.loads(curl("https://ecos.bok.or.kr/api/StatisticSearch/%s/json/kr/1/%d/%s/%s/%s/%s/%s" % (key or "sample", size, stat, cyc, w[0], w[-1], item), 20))
        if "StatisticSearch" in d:
            for r in d["StatisticSearch"]["row"]:
                rows[r["TIME"]] = _num(r["DATA_VALUE"])
        elif (d.get("RESULT") or {}).get("CODE") != "INFO-200":  # INFO-200 = 그 기간 자료 없음
            raise RuntimeError("한국은행: %s" % str((d.get("RESULT") or {}).get("MESSAGE") or d)[:80])
    if full and not rows:
        raise RuntimeError("한국은행: %s 자료 없음" % sid)
    return sorted(rows.items())


def fetch_ust(curl, kind, full, now, parts=None):
    cols, rows = UST[kind], {s: {} for s in UST[kind]}
    parts = parts or [("", str(now.year - i)) for i in range(YEARS_M - 1)] if full else [("_month", now.strftime("%Y%m"))] + (
        [("_month", (now.replace(day=1) - timedelta(days=1)).strftime("%Y%m"))] if now.day < 8 else [])
    for suffix, val in parts:
        for pr in ET.fromstring(curl(UST_URL % (kind, suffix, val), 40)).iter():
            if pr.tag.endswith("}properties"):
                r = {x.tag.split("}")[-1]: (x.text or "").strip() for x in pr}
                for s, col in cols.items():
                    if _num(r.get(col)) is not None:
                        rows[s][r.get("NEW_DATE", "")[:10]] = _num(r[col])
    return {s: sorted(v.items()) for s, v in rows.items()}


def fetch_bls(curl, sid):
    d = json.loads(curl("https://api.bls.gov/publicAPI/v1/timeseries/data/" + BLS[sid], 25))
    if d.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("미국 노동통계국: %s" % str(d.get("message"))[:80])
    return [(r["year"] + r["period"][1:], _num(r["value"])) for r in d["Results"]["series"][0]["data"] if "M01" <= r["period"] <= "M12"]


def fetch_deficit(curl, full=False):
    """미국 연방 재정수지(월, 십억달러, 적자 = 음수)"""
    rows, old = json.loads(curl(MTS_URL, 25))["data"], {}
    last = rows[0]["record_date"]
    if full:  # 회계연도 마지막 달(9월) 보고서에는 그해와 지난해 열두 달이 다 있다 → 두 해 걸러 하나씩
        y = int(last[:4]) - (0 if int(last[5:7]) >= 9 else 1)
        for d in ("%d-09-30" % (y - 2), "%d-09-30" % y):
            old.update(_deficit(json.loads(curl(MTS_URL + "&filter=record_date:eq:" + d, 25))["data"], d))
    out = _deficit(rows, last)
    return sorted(dict(old, **out).items())


def _deficit(rows, last):
    """월간 재정보고서 한 달 치 → {달: 값}"""
    MON, out = {m: i + 1 for i, m in enumerate("January February March April May June July August September October November December".split())}, {}
    fy = int(last[:4]) + (1 if int(last[5:7]) >= 10 else 0)
    for r in rows:
        m, v = MON.get(r["classification_desc"]), _num(r["current_month_dfct_sur_amt"])
        if r["record_date"] != last or not m or v is None:
            continue
        y = (fy if int(r["line_code_nbr"]) >= 160 else fy - 1) - (1 if m >= 10 else 0)
        out["%04d%02d" % (y, m)] = round(-v / 1e9, 1)
    return out


def fetch_debt(curl, full, now, since=None):
    """미국 연방정부 부채 총액(조 달러)"""
    since = since or (now - timedelta(days=365 * 3 if full else 20)).strftime("%Y-%m-%d")
    d = json.loads(curl("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny?fields=record_date,tot_pub_debt_out_amt"
                        "&filter=record_date:gte:%s&sort=record_date&page%%5Bsize%%5D=9000" % since, 30))["data"]
    return [(r["record_date"], round(_num(r["tot_pub_debt_out_amt"]) / 1e12, 3)) for r in d if _num(r["tot_pub_debt_out_amt"])]


def fetch_soma(curl):
    """연준이 들고 있는 국채·MBS(조 달러, 매주) — 뉴욕 연은"""
    rows = json.loads(curl("https://markets.newyorkfed.org/api/soma/summary.json", 30))["soma"]["summary"]
    return [(r["asOfDate"], round(_num(r["total"]) / 1e12, 3)) for r in rows if _num(r["total"])]


def fetch_m2_us(curl):
    """미국 M2(계절조정, 십억 달러) — 연준 H.6 표 1 (최근 17개월)"""
    MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
    out = {}
    for tr in re.findall(r"<tr.*?</tr>", curl("https://www.federalreserve.gov/releases/h6/current/default.htm", 30), re.S | re.I):
        cells = [re.sub(r"<[^>]+>|&nbsp;|\s+", " ", c).strip() for c in re.findall(r"<t[hd].*?</t[hd]>", tr, re.S | re.I)]
        m = re.match(r"([A-Za-z]{3})[a-z]*\.? +(\d{4})", cells[0]) if len(cells) > 3 else None
        if not m or m.group(1).lower() not in MON:
            continue
        t = "%s%02d" % (m.group(2), MON[m.group(1).lower()])
        if t in out:  # 두 번째 표부터는 다른 자료
            break
        v = _num(cells[2])
        if v and v > 10000:
            out[t] = v
    if len(out) < 12:
        raise RuntimeError("연준 H.6 표를 읽지 못함")
    return sorted(out.items())


def fetch_empire(curl):
    """뉴욕 제조업 지수(계절조정). 0보다 크면 좋아졌다는 회사가 더 많음"""
    lines = curl("https://www.newyorkfed.org/medialibrary/media/Survey/Empire/data/ESMS_SeasonallyAdjusted_Diffusion.csv", 30).strip().splitlines()
    k = lines[0].strip().lstrip("\ufeff").split(",").index("GACDISA")
    return [(x.split(",")[0].replace("-", "")[:6], _num(x.split(",")[k])) for x in lines[1:]]


def fetch_pce(curl):
    """PCE 물가(1년 전 대비 %) — 댈러스 연은 표 '12-month PCE inflation' (최근 6개월, 받을 때마다 DB에 쌓임)"""
    MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
    h = curl("https://www.dallasfed.org/research/pce", 30)
    i = h.lower().find("12-month pce inflation")
    m = re.search(r"<table.*?</table>", h[i:], re.S | re.I) if i >= 0 else None
    rows = [[re.sub(r"<[^>]+>|&nbsp;|\s+", " ", c).strip() for c in re.findall(r"<t[hd].*?</t[hd]>", tr, re.S | re.I)]
            for tr in re.findall(r"<tr.*?</tr>", m.group(0), re.S | re.I)] if m else []
    head = next((r for r in rows if sum(bool(re.match(r"\d\d-[A-Za-z]{3}$", x)) for x in r) >= 3), None)
    if not head:
        raise RuntimeError("PCE: 댈러스 연은 표를 읽지 못함")
    out = {}
    for r in rows:
        sid = {"PCE": "pce", "PCE ex F&E": "pce_core", "Trimmed mean": "pce_trim"}.get((r[0] if r else "").replace("&amp;", "&"))
        if sid and len(r) == len(head):
            out[sid] = [("20%s%02d" % (t[:2], MON[t[3:].lower()]), _num(v)) for t, v in zip(head[1:], r[1:]) if re.match(r"\d\d-[A-Za-z]{3}$", t)]
    if not out.get("pce") or not out.get("pce_core"):
        raise RuntimeError("PCE: 댈러스 연은 표 모양이 바뀜")
    return out


def fetch_profit(code):
    """연간 영업이익(억원)과 증권사 추정치 — 한투 '종목추정실적'. 추정한 해는 '2026E'처럼 E가 붙는다"""
    key, secret, _ = kis.credentials()
    if not key:
        raise RuntimeError("영업이익: 한투 키 없음")
    d, _c = kis.Kis(key, secret).get("/uapi/domestic-stock/v1/quotations/estimate-perform", "HHKST668300C0", {"SHT_CD": code})
    rows = d.get("output2") or []   # 매출액 · 증감률 · 영업이익 · 증감률 · 순이익 · 증감률
    if len(rows) < 3:
        raise RuntimeError("영업이익: 자료 없음")
    out = []
    for k, x in enumerate(d.get("output4") or [], 1):
        dt, v = str(x.get("dt") or ""), _num(rows[2].get("data%d" % k))
        if dt[:4].isdigit() and v is not None:
            out.append((dt[:4] + ("E" if "E" in dt.upper() or int(dt[:4]) >= now_kst().year else ""), v))
    return out


# ---------------------------------------------------------------- 옛날 자료 (지표마다 한 번만)
def _thin(rows, now):
    """날마다 나오는 자료는 3년보다 오래된 것은 달마다 마지막 값만 남긴다"""
    cut = (now - timedelta(days=365 * 3 + 30)).strftime("%Y-%m-01")
    return sorted({(t[:7] if t < cut else t): (t, v) for t, v in sorted(rows)}.values())


def hist_ecos(curl, sid, key, now):
    stat, cyc, item = ECOS[sid]
    y0 = ECOS_FROM.get(sid, SINCE)
    n = {"M": (now.year - y0) * 12 + now.month, "Q": (now.year - y0) * 4 + (now.month + 2) // 3, "A": now.year - y0 + 1}[cyc]
    return fetch_ecos(curl, sid, True, key, now, n)


def hist_ust(curl, kind, now):
    out = {s: [] for s in UST[kind]}
    for y in range(2003 if "real" in kind else 2000, now.year - YEARS_M + 2):  # 물가연동국채 금리는 2003년부터
        for s, rows in fetch_ust(curl, kind, True, now, [("", str(y))]).items():
            out[s] += rows
    return {s: _thin(r, now) for s, r in out.items()}


def hist_bls(now):
    """열 해씩 세 번에 다섯 지표를 한꺼번에 (키 없이 하루 25번 안에서)"""
    import market
    ids, out = {v: k for k, v in BLS.items()}, {s: [] for s in BLS}
    for y in (now.year - 29, now.year - 19, now.year - 9):
        body = json.dumps({"seriesid": list(ids), "startyear": str(y), "endyear": str(y + 9)})
        r = subprocess.run([market.CURL, "-sS", "--max-time", "40", "-A", dallasfed.UA, "-H", "Content-Type: application/json", "-d", body,
                            "https://api.bls.gov/publicAPI/v1/timeseries/data/"], capture_output=True)
        d = json.loads(r.stdout.decode("utf-8") or "{}")
        if d.get("status") != "REQUEST_SUCCEEDED":
            raise RuntimeError("미국 노동통계국: %s" % str(d.get("message") or r.stderr.decode("utf-8", "ignore"))[:80])
        for x in d["Results"]["series"]:
            out[ids[x["seriesID"]]] += [(p["year"] + p["period"][1:], _num(p["value"])) for p in x["data"] if "M01" <= p["period"] <= "M12" and int(p["year"]) >= SINCE]
    return out


def hist_m2_us(curl):
    """연준 H.6 전체 기록 파일에서 M2(계절조정, 십억 달러)"""
    rows = list(csv.reader(curl("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H6&series=798e2796917702a5f8423426ba7e6b42&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package", 40).lstrip("\ufeff").splitlines()))
    k = next((r.index("M2.M") for r in rows[:8] if "M2.M" in r), None)
    if k is None:
        raise RuntimeError("연준 H.6 파일 모양이 바뀜")
    return [(r[0].replace("-", ""), _num(r[k])) for r in rows if re.match(r"\d{4}-\d\d$", r[0]) and int(r[0][:4]) >= SINCE and _num(r[k])]


def hist_deficit(curl, now):
    out = {}
    for y in range(2016, now.year + 1, 2):  # 이 자료는 2015년에 시작. 9월 보고서 하나에 두 해가 들어 있다
        d = "%d-09-30" % y
        if d < now.strftime("%Y-%m-%d"):
            out.update(_deficit(json.loads(curl(MTS_URL + "&filter=record_date:eq:" + d, 25))["data"], d))
    return sorted(out.items())


def history(curl, budget=20):
    """2000년부터의 자료를 지표마다 한 번만 받아 빈 곳을 채운다(이미 있는 값은 그대로). budget초가 지나면 나머지는 다음 갱신 때"""
    import company
    now, t0, key, dart = now_kst(), time.time(), ecos_key(), company.dart_key()
    jobs = [("ecos_" + s, lambda s=s: {s: hist_ecos(curl, s, key, now)}) for s in ECOS]
    jobs += [("ust_" + k, lambda k=k: hist_ust(curl, k, now)) for k in UST]
    jobs += [("bls", lambda: hist_bls(now)), ("m2_us", lambda: {"m2_us": hist_m2_us(curl)}), ("deficit", lambda: {"deficit": hist_deficit(curl, now)}),
             ("debt", lambda: {"debt": _thin(fetch_debt(curl, True, now, "1999-01-01"), now)}), ("pce", fedcast.pce_actual),
             ("gdpnow", lambda: {k: v for k, v in fedcast.gdpnow("").items() if not k.startswith("_")}), ("house_kr", lambda: {"house_kr": dallasfed.house_kr("")}),
             ("fg", lambda: {"fg": feargreed.fetch("2020-09-21")[0]})]
    if dart:
        jobs += [("opq_" + cd, lambda cd=cd: {"opq_" + cd: company.quarter_op(dart, cd + ".KS", range(2016, now.year - 1, 2))}) for cd, _n in FIRMS]
    c = _db()
    try:
        done = json.loads(marketdb._meta(c, "econ_hist", "[]") or "[]")
        c.commit()
        todo, errs, n = [j for j in jobs if j[0] not in done], [], 0

        def one(j):
            if time.time() - t0 > budget:
                return j, None, None
            try:
                return j, j[1](), None
            except Exception as e:  # noqa: BLE001
                return j, None, "%s · %s" % (j[0], str(e)[:120])
        with ThreadPoolExecutor(max_workers=4) as ex:
            for j, res, err in ex.map(one, todo):
                if err:
                    errs.append(err)
                if res is None:
                    continue
                for s, rows in res.items():
                    c.executemany("INSERT OR IGNORE INTO econ VALUES (?,?,?)", [(s, t, v) for t, v in rows if v is not None])
                done.append(j[0])
                n += 1
                marketdb._set_meta(c, "econ_hist", json.dumps(done))
                c.commit()
    finally:
        c.close()
    if todo:
        log("경제지표 옛날 자료 %d/%d건 채움 · %.1f초%s" % (n, len(todo), time.time() - t0, " · " + "; ".join(errs[:3]) if errs else ""))
    return len(todo) - n


def refresh(curl, force=False):
    now, t0, errs = now_kst(), time.time(), []
    c = _db()
    try:
        have = dict(c.execute("SELECT sid, COUNT(*) FROM econ GROUP BY sid"))
        new = lambda ids: any(not have.get(s) for s in ids)  # noqa: E731  새로 넣은 지표는 바로 받음
        due = lambda k: force or time.time() >= float(marketdb._meta(c, "econ_next_" + k, 0) or 0)  # noqa: E731
        key, jobs = ecos_key(), []
        c.commit()
        if due("ecos") or new(ECOS):
            for s, (_st, cyc, _i) in ECOS.items():
                if not due("ecos") and have.get(s):
                    continue
                full = have.get(s, 0) < {"M": 30, "Q": 12, "A": 6}[cyc]
                jobs.append(("ecos", s, lambda s=s, full=full: {s: fetch_ecos(curl, s, full, key, now)}))
        if due("ust") or new(["debt"]):
            for kd in UST:
                full = have.get(next(iter(UST[kd])), 0) < 300
                jobs.append(("ust", kd, lambda kd=kd, full=full: fetch_ust(curl, kd, full, now)))
            jobs.append(("ust", "deficit", lambda: {"deficit": fetch_deficit(curl, have.get("deficit", 0) < 30)}))
            jobs.append(("ust", "debt", lambda: {"debt": fetch_debt(curl, have.get("debt", 0) < 300, now)}))
        if due("fed"):
            jobs += [("fed", s, lambda s=s, f=f: {s: f(curl)}) for s, f in (("soma", fetch_soma), ("m2_us", fetch_m2_us), ("empire", fetch_empire))]
        if due("fed") or new(["pce", "pce_core"]):
            jobs.append(("fed", "pce", lambda: fetch_pce(curl)))
        if due("dal") or new(["wei", "igrea", "tmos", "shale", "house_kr"]):
            jobs += [("dal", s, lambda s=s: {s: getattr(dallasfed, s)()}) for s in ("wei", "igrea", "tmos", "pce_trim", "shale")]
            last_hp = (c.execute("SELECT MAX(t) FROM econ WHERE sid='house_kr'").fetchone() or [""])[0] or ""
            jobs.append(("dal", "house_kr", lambda: {"house_kr": dallasfed.house_kr(last_hp)}))
        if due("cnn"):
            jobs.append(("cnn", "공포·탐욕지수", lambda: dict(zip(("fg", "_fg_parts"), feargreed.fetch()))))
        if due("est"):
            last_q = (c.execute("SELECT MAX(t) FROM econ WHERE sid='gdp_adv'").fetchone() or [""])[0] or ""
            jobs += [("est", "물가 예측", fedcast.inflation), ("est", "GDPNow", lambda: fedcast.gdpnow(last_q))]
        import company
        dart = company.dart_key()
        if dart and due("opq"):
            jobs += [("opq", n + " 분기 실적", lambda cd=cd: {"opq_" + cd: company.quarter_op(dart, cd + ".KS")}) for cd, n in FIRMS]
        if due("bls"):
            jobs += [("bls", s, lambda s=s: {s: fetch_bls(curl, s)}) for s in BLS]
        if due("kis"):
            jobs += [("kis", n, lambda cd=cd: {"op_" + cd: fetch_profit(cd)}) for cd, n in FIRMS]

        refused = set()  # 거절당하면 하루 쉼

        def one(j):
            try:
                return j, j[2](), None
            except Exception as e:  # noqa: BLE001
                if isinstance(e, feargreed.Refused):
                    refused.add(j[0])
                return j, None, "%s · %s" % (j[1], str(e)[:120])
        bad, got = set(), []
        with ThreadPoolExecutor(max_workers=4) as ex:
            for j, res, err in ex.map(one, jobs):
                if err:
                    bad.add(j[0])
                    errs.append(err)
                got += list((res or {}).items())
        for s, rows in got:  # 다 받은 뒤 한꺼번에 (받는 동안 DB를 잠그지 않게)
            if s.startswith("_"):  # 표에 넣지 않는 덧붙임 자료
                marketdb._set_meta(c, "econ" + s, rows if isinstance(rows, str) else json.dumps(rows, ensure_ascii=False))
                continue
            if s.startswith("op_") and rows:
                c.execute("DELETE FROM econ WHERE sid=?", (s,))
            _save(c, s, rows)
        for g in set(j[0] for j in jobs):
            marketdb._set_meta(c, "econ_next_" + g, time.time() + (24 * 3600 if g in refused else RETRY if g in bad else GROUP_EVERY.get(g, EVERY)))
        if jobs:
            marketdb._set_meta(c, "econ_errors", json.dumps(errs, ensure_ascii=False))
            marketdb._set_meta(c, "econ_at", time.time())
        c.commit()
    finally:
        c.close()
    if jobs:
        log("경제지표 %d건 받음, 실패 %d · %.1f초%s" % (len(jobs), len(errs), time.time() - t0, " · " + "; ".join(errs[:3]) if errs else ""))
        history(curl)
    return len(jobs)


def log(msg):
    import market
    market.log(msg)


# ---------------------------------------------------------------- 계산
def yoy(rows):
    d = dict(rows)
    return [(t, round((v / d[p] - 1) * 100, 2)) for t, v in rows for p in ["%04d%s" % (int(t[:4]) - 1, t[4:])] if d.get(p)]


def roll12(rows):
    out = []
    for i in range(11, len(rows)):
        w = rows[i - 11:i + 1]
        if (int(w[-1][0][:4]) * 12 + int(w[-1][0][4:])) - (int(w[0][0][:4]) * 12 + int(w[0][0][4:])) == 11:
            out.append((w[-1][0], sum(x[1] for x in w)))
    return out


def label(t):
    if len(t) == 10:
        return "%d/%d" % (int(t[5:7]), int(t[8:]))
    if "Q" in t:
        return "%s년 %s분기" % (t[2:4], t[5])
    return "%s년 %d월" % (t[2:4], int(t[4:])) if len(t) == 6 else t + "년"


def pick(rows, back):
    return rows[-1 - back][1] if len(rows) > back else None


def taylor(core, unemp, rate):
    """i = 2 + 물가 + 0.5(물가 − 2) + 0.5 × 산출갭, 산출갭 ≈ 2 × (자연실업률 − 실업률)"""
    u, r, out = dict(unemp), dict(rate), []
    for t, p in core:
        if t in u:
            gap = 2 * (NATURAL_UNEMP - u[t])
            out.append((t, round(NEUTRAL_RATE + p + .5 * (p - TARGET) + .5 * gap, 2), r.get(t)))
    return out


def build(now=None):
    now = now or now_kst()
    c = _db()
    try:
        S = _load(c)
        errs = json.loads(marketdb._meta(c, "econ_errors", "[]") or "[]")
        at = float(marketdb._meta(c, "econ_at", 0) or 0)
        nxt = min([float(marketdb._meta(c, "econ_next_" + g, 0) or 0) for g in ("ecos", "ust", "bls", "fed", "dal", "cnn", "est")])
        est_at = {k: marketdb._meta(c, "econ_%s_at" % k, "") or "" for k in ("now", "gdpnow")}
        fgp = json.loads(marketdb._meta(c, "econ_fg_parts", "[]") or "[]")
        n = c.execute("SELECT COUNT(*) FROM econ").fetchone()[0]
    finally:
        c.close()
    g = lambda s: S.get(s) or []  # noqa: E731
    cards = []
    pp = lambda v, d=2: ("+" if v > 0 else "−" if v < 0 else "") + ("%.*f" % (d, abs(v)))  # noqa: E731

    def card(no, name, about, rows, value, unit, note, tone, state, how, src, live=None, dec=2, line=None, second=None, book=None, zero=None, to=None):
        to = cards if to is None else to
        if not rows:
            to.append({"no": no, "name": name, "about": about, "empty": True, "src": src})
            return
        last, day = rows[-1][0], len(rows[-1][0]) == 10
        if day:  # 날마다·주마다 나오는 자료는 달마다 마지막 값만 그린다 (이번 달은 지금까지의 마지막 값)
            rows = sorted({t[:4] + t[5:7]: x for t, x in rows}.items())
        freq = "분기별" if "Q" in rows[-1][0] else "연간" if len(rows[-1][0]) == 4 else "월별"
        if second:
            second = dict(second, pts=second["pts"][-len(rows):])
        to.append({"no": no, "name": name, "about": about, "value": value, "unit": unit, "note": note, "tone": tone, "state": state, "how": how, "src": src,
                      "live": live, "dec": dec, "line": line, "second": second, "book": book, "zero": zero, "asof": label(last), "freq": freq, "byday": day,
                      "pts": [[label(t), v] for t, v in rows]})

    # 1 장단기금리차
    y2, y3 = dict(g("y2")), dict(g("y3m"))
    sp = [(t, round(v - y2[t], 2)) for t, v in g("y10") if t in y2]
    sp3 = [(t, round(v - y3[t], 2)) for t, v in g("y10") if t in y3]
    v = pick(sp, 0)
    was = [x for _t, x in sp[-500:]]
    st = None if v is None else ("bad", "역전 — 침체 경고") if v < 0 else ("warn", "역전에서 풀리는 중") if min(was) < 0 and v < 0.5 else ("mid", "차이가 좁음") if v < 0.5 else ("good", "정상 (우상향)")
    card(1, "장단기금리차", "경기", sp, v, "%p", "10년−3개월 %s%%p" % pp(pick(sp3, 0)) if sp3 else "", *(st or ("mid", "")),
         "美 국채 10년 − 2년. 0 아래(역전)로 갔다가 다시 벌어질 때를 경기 침체 신호로 많이 봐요.", "미국 재무부", zero=0)
    # 2 테일러 룰
    core = yoy(g("core_us"))
    tl = taylor(core, g("unemp_us"), g("rate_us"))
    cur = pick(g("rate_us"), 0)
    if tl and cur is not None:
        gap = round(tl[-1][1] - cur, 2)
        st = ("warn", "실제 금리가 룰보다 낮음 → 올릴 이유") if gap > .5 else ("good", "실제 금리가 룰보다 높음 → 내릴 여지") if gap < -.5 else ("mid", "룰과 비슷")
        card(2, "테일러 룰", "금리", [(t, a) for t, a, _r in tl], tl[-1][1], "%", "실제 정책금리 %.2f%% (차이 %s%%p)" % (cur, pp(gap)), *st,
             "물가와 고용으로 계산한 '적정' 美 기준금리. 계산: 2 + 근원물가 + 0.5×(근원물가−2) + (4.2−실업률). 근원 CPI로 계산해 PCE로 할 때보다 조금 높게 나와요.",
             "미국 노동통계국 · 한국은행", second={"name": "실제 정책금리", "pts": [r for _t, _a, r in tl]})
    else:
        card(2, "테일러 룰", "금리", [], None, "", "", "", "", "", "미국 노동통계국 · 한국은행")
    # 3 엔
    v = pick(g("jpy"), 0)
    card(3, "일본 엔 (달러/엔)", "경제 위기", g("jpy"), v, "엔", "1년 전 %.1f엔" % pick(g("jpy"), 12) if len(g("jpy")) > 12 else "",
         *(("mid", "") if v is None else ("bad", "105엔 근처 — 위기 경계") if v <= 110 else ("warn", "엔 강세로 접근 중") if v <= 120 else ("mid", "105엔과는 거리가 멂")),
         "위기가 오면 안전자산인 엔으로 돈이 몰려 달러/엔이 떨어져요. 빠르게 떨어지는지가 중요해요.", "한국은행(월평균) · 지금 값은 한투", live="JPY=X", line=105, book="105엔에 가까워지면 위험 신호")
    # 4 유가
    v = pick(g("wti"), 0)
    card(4, "유가 (WTI)", "인플레이션", g("wti"), v, "달러", "1년 전 %.1f달러" % pick(g("wti"), 12) if len(g("wti")) > 12 else "",
         *(("mid", "") if v is None else ("good", "80달러 아래 — 물가 안정권") if v <= 80 else ("warn", "80달러 위 — 물가 부담") if v <= 100 else ("bad", "100달러 위 — 물가 위험")),
         "기름값이 오르면 몇 달 뒤 물가가 따라 오르고 금리를 내리기 어려워져요.", "한국은행(월평균) · 지금 값은 한투", live="CL=F", line=80, book="배럴당 80달러 이하면 안정 (2022년 기준)")
    # 5 실질금리
    r = g("real10")
    v, p = pick(r, 0), pick(r, 63)
    ch = round(v - p, 2) if v is not None and p is not None else None
    card(5, "실질금리 (美 10년)", "세계 증시", r, v, "%", "3개월 전보다 %s%%p" % pp(ch) if ch is not None else "",
         *(("mid", "큰 변화 없음") if ch is None or abs(ch) < .15 else ("bad", "오르는 중 — 증시에 부담") if ch > 0 else ("good", "내리는 중 — 증시에 도움")),
         "물가를 뺀 진짜 금리(물가연동국채). 오르면 주식·금의 매력이 줄고, 내리면 늘어요. 이자가 없는 금은 특히 그래요. 높이보다 방향을 봐요.", "미국 재무부", zero=0)
    # 6 수출금액지수
    ey, sy = yoy(g("exp")), yoy(g("exp_semi"))
    v, p = pick(ey, 0), pick(ey, 3)
    card(6, "韓 수출 (수출금액지수)", "한국 증시", ey, v, "% (1년 전 대비)", "지수 %.1f · 반도체 %s%%" % (g("exp")[-1][1], pp(pick(sy, 0), 1)) if sy else "",
         *(("mid", "") if v is None else ("bad", "수출 감소 중") if v < 0 else ("good", "늘고 있고 더 빨라지는 중") if p is None or v >= p else ("warn", "늘지만 속도는 느려지는 중")),
         "한국 증시는 수출, 특히 반도체를 따라가요. 증가율이 꺾이는 때를 눈여겨봐요.", "한국은행", dec=1, zero=0, second={"name": "반도체", "pts": [x for _t, x in sy[-len(ey):]]} if len(sy) >= len(ey) else None)
    # 7 건축허가
    py = yoy(roll12(g("permit")))
    v = pick(py, 0)
    tot = roll12(g("permit"))
    card(7, "건축허가 면적", "한국 부동산", py, v, "% (최근 12개월, 1년 전 대비)", "최근 12개월 %s만㎡" % format(round(tot[-1][1] / 1e4), ",") if tot else "",
         *(("mid", "") if v is None else ("warn", "허가 감소 — 2~3년 뒤 공급 부족") if v < -5 else ("mid", "허가 증가 — 2~3년 뒤 공급 늘어남") if v > 5 else ("mid", "작년과 비슷")),
         "허가 → 착공 → 입주까지 2~3년. 지금 허가가 줄면 나중에 공급이 줄어요. 주택뿐 아니라 모든 건물의 면적이에요.", "한국은행(국토교통부)", dec=1, zero=0)
    # 8 인구
    old, yr = [x for x in g("old") if x[0] <= str(now.year)], str(now.year)
    pop, br = dict(g("pop")), g("birth")
    v = pick(old, 0)
    card(8, "인구 (65세 이상 비율)", "국가의 미래", old, v, "%", " · ".join(filter(None, ["총인구 %s만 명" % format(round(pop[yr] / 1e4), ",") if yr in pop else "",
                                                                             "합계출산율 %.2f명(%s)" % (br[-1][1], br[-1][0]) if br else ""])),
         "warn" if v and v >= 20 else "mid", "초고령사회 (20% 이상)" if v and v >= 20 else "고령사회", "일하는 인구가 줄면 성장률이 낮아져요. 아주 천천히 움직여서 1년에 한 번 보면 충분해요.", "한국은행(통계청 추계)", dec=1)
    # 9 구리·철광석
    for no, sid, name, about, live, how in ((9, "copper", "구리", "세계 경제", "LME-CU", "공장·전기·건설에 두루 쓰여 세계 경기를 먼저 보여 줘요."),
                                            (9, "iron", "철광석", "중국 경제", None, "대부분 중국이 사들여 중국 건설·제조업 경기를 보여 줘요.")):
        r = g(sid)
        v, p = pick(r, 0), pick(r, 6)
        ch = (v / p - 1) * 100 if v and p else None
        card(no, name, about, r, v, "달러/톤", "6개월 전보다 %s%%" % pp(ch, 1) if ch is not None else "",
             *(("mid", "큰 변화 없음") if ch is None or abs(ch) < 5 else ("good", "오르는 중 — 경기 좋아지는 쪽") if ch > 0 else ("bad", "내리는 중 — 경기 식는 쪽")),
             how, "한국은행(월평균)" + (" · 지금 값은 한투" if live else ""), live=live, dec=0 if sid == "copper" else 1)
    # 보너스 영업이익 — 분기 실적(OpenDART). 키가 없으면 한투의 연간 실적·추정
    firms = []
    for cd, nm in FIRMS:
        qr, yr_ = g("opq_" + cd), g("op_" + cd)
        r = qr or yr_
        if not r:
            continue
        est = next((x for x in yr_ if x[0].endswith("E")), None)
        done = [k for k, x in enumerate(r) if not x[0].endswith("E")]
        k = done[-1] if done else len(r) - 1
        t, v = r[k]
        b = dict(r).get("%d%s" % (int(t[:4]) - 1, t[4:]))
        ch = None if b is None else (v / b - 1) * 100 if b > 0 else None
        firms.append({"no": "", "name": nm + " 영업이익", "about": "기업 주가", "sym": cd + ".KS", "bars": True, "value": round(v / 1e4, 2), "unit": "조 원", "dec": 1, "asof": label(t.rstrip("E")), "freq": "분기별" if qr else "연간",
                      "pts": [[label(a) if "Q" in a else a[:4] + ("년 추정" if a.endswith("E") else "년"), round(x / 1e4, 2)] for a, x in r],
                      "tone": "mid" if ch is None and v > 0 else "bad" if v < 0 or (ch or 0) < 0 else "good",
                      "state": "적자" if v < 0 else "흑자 전환" if b is not None and b <= 0 else "" if ch is None else "1년 전보다 %s%% %s" % (format(abs(round(ch)), ","), "늘어남" if ch >= 0 else "줄어듦"),
                      "note": "%s년 증권사 추정 %.0f조 원" % (est[0][:4], est[1] / 1e4) if est else "", "how": "주가는 길게 보면 영업이익을 따라가요. 1년 전 같은 분기와 비교하고, 늘어나는 속도가 꺾이는지 봐요.",
                      "src": "OpenDART 분기·사업보고서 (추정은 한국투자증권)" if qr else "한국투자증권 종목추정실적"})

    # 『경제지표 알고 갑시다』 — 사용자가 정리한 메모의 장 순서와 해설
    chapters = []

    def chapter(no, title, text, links=None, quotes=None):
        chapters.append({"no": no, "title": title, "text": text, "items": [], "links": links or [], "quotes": quotes or []})
        return chapters[-1]["items"]

    def core9(to, *nos):
        """'핵심 9' 카드를 이 장에 넣는다 (no = 책의 번호, 화면의 '핵심 9' 버튼이 이 번호로 모은다)"""
        to.extend(x for n_ in nos for x in cards if x["no"] == n_)

    def tile(to, name, rows, unit, how, src, dec=1, back=1, bname="직전", signed=False, state=None, note=None, **kw):
        """작은 카드 하나. state = (색, 말), 없으면 직전 대비"""
        v, p = pick(rows, 0), pick(rows, back)
        d = None if v is None or p is None else round(v - p, dec)
        diff = "" if d is None else "%s과 같음" % bname if d == 0 else "%s보다 %s%s" % (bname, pp(d, dec), {"%": "%p", "% (연율)": "%p"}.get(unit, unit))
        card("", name, "", rows, v, unit, " · ".join(x for x in (note, diff) if x), *(state or ("mid", "")), how, src, dec=dec, to=to, zero=0 if signed else None, **kw)
        if to and not to[-1].get("empty"):
            to[-1]["signed"] = signed

    def grow4(rows):
        """전분기 대비 → 1년 전 대비"""
        out = []
        for k in range(3, len(rows)):
            x = 1.0
            for _t, r_ in rows[k - 3:k + 1]:
                x *= 1 + r_ / 100
            out.append((rows[k][0], round((x - 1) * 100, 2)))
        return out

    def phase(rows, n=6):
        """정책금리 국면: 최근 n개월 안의 마지막 움직임"""
        for k in range(len(rows) - 1, max(0, len(rows) - n), -1):
            d = rows[k][1] - rows[k - 1][1]
            if abs(d) > .01:
                return ("warn", "인상기", label(rows[k][0])) if d > 0 else ("good", "인하기", label(rows[k][0]))
        return ("mid", "동결", "")

    def zone(x):   # 메모: 적정 물가 2~2.5%
        return None if x is None else ("good", "적정 범위 (2~2.5%) 안쪽") if x <= 2.5 else ("warn", "적정 범위보다 높음") if x < 4 else ("bad", "많이 높음")

    gu, gk = grow4(g("gdp_us")), grow4(g("gdp_kr"))
    cu, ck = yoy(g("cpi_us")), yoy(g("cpi_kr"))
    ub, kb = "미국 노동통계국", "한국은행"

    def fair(gdp, cpi, ten):
        """금리 = 성장률 + 물가 (분기별) 와 실제 10년 금리"""
        qend = {t: "%s%02d" % (t[:4], int(t[5]) * 3) for t, _v in gdp}
        c_, t_ = dict(cpi), dict(ten)
        return [(t, round(v_ + c_[qend[t]], 2), t_.get(qend[t])) for t, v_ in gdp if qend[t] in c_]
    m10 = {}
    for t, v_ in g("y10"):
        m10[t[:4] + t[5:7]] = v_
    fu, fk = fair(gu, cu, list(m10.items())), fair(gk, ck, g("kr10"))

    # 3장
    it = chapter("3장", "성장", "미국은 고용, 한국은 수출이 성장의 핵심이에요. 금리는 크게 보면 성장률과 물가의 합이라, 잘 크는 나라일수록 금리가 높아요. 성장이 멈추면 일자리와 소비가 같이 줄어드는 악순환이 와요.")
    for nm, r in (("美 GDP 성장률", gu), ("韓 GDP 성장률", gk)):
        v, p = pick(r, 0), pick(r, 1)
        tile(it, nm, r, "%", "1년 전 같은 분기와 비교한 실질 성장률. 숫자보다 1년 뒤에도 이어질지가 중요해요.", kb, signed=True, bname="앞 분기",
             state=None if v is None or p is None else ("bad", "마이너스 성장") if v < 0 else ("good", "빨라지는 중") if v > p + .1 else ("warn", "느려지는 중") if v < p - .1 else ("mid", "비슷한 속도"))
    gn, ga = g("gdpnow"), dict(g("gdp_adv"))
    v = pick(gn, 0)
    tile(it, "美 이번 분기 성장률 예측 (GDPNow)", gn, "% (연율)", "이미 나온 소비·생산·고용 통계로 계산한 이번 분기 성장률이에요. 새 통계가 나올 때마다 바뀌고, 분기 초에는 크게 흔들려요. 앞 분기 대비를 1년 속도로 환산한 값이라 위의 '1년 전 대비' 성장률과 바로 비교하면 안 돼요. 연은의 공식 전망은 아니에요.",
         "애틀랜타 연은 GDPNow", signed=True, bname="앞 분기 마지막 예측", note="%s에 갱신" % label(est_at["gdpnow"]) if est_at["gdpnow"] else None, second={"name": "실제 첫 발표", "pts": [ga.get(t) for t, _x in gn]},
         state=None if v is None else ("bad", "마이너스 성장 예상") if v < 0 else ("warn", "많이 느려질 전망") if v < 1 else ("mid", "보통 속도 전망") if v <= 3 else ("good", "빠르게 클 전망"))
    core9(it, 6)
    for nm, r in (("美 성장률 + 물가", fu), ("韓 성장률 + 물가", fk)):
        rr = [(t, a) for t, a, _b in r]
        b = r[-1][2] if r else None
        df_ = round(b - r[-1][1], 1) if b is not None else None
        tile(it, nm, rr, "%", "'금리 = 성장률 + 물가'로 어림한 적정 금리(실선)와 실제 10년 국채 금리(점선)예요. 실제 금리가 한참 낮으면 돈값이 싼 편, 높으면 비싼 편이에요.", "한국은행 · 미국 재무부 · 미국 노동통계국",
             note="실제 10년 금리 %.2f%%" % b if b is not None else None, back=10**6,
             state=None if df_ is None else ("mid", "금리와 비슷") if abs(df_) < 1 else ("good", "금리가 싼 편") if df_ < 0 else ("warn", "금리가 비싼 편"), second={"name": "실제 10년 국채 금리", "pts": [x for _t, _a, x in r]})
    dal = "댈러스 연은"
    w = g("wei")
    v, p = pick(w, 0), pick(w, 13)
    tile(it, "美 주간 경제지수 (WEI)", w, "%", "소매 판매·실업수당·전력 사용량 등 10가지를 묶어 매주 내는 성장률 어림값. 분기마다 나오는 GDP보다 훨씬 빨라요. 한 주 값은 들쭉날쭉해서 흐름으로 봐요.", dal, signed=True, back=13, bname="3개월 전",
         state=None if v is None or p is None else ("bad", "마이너스 성장") if v < 0 else ("good", "빨라지는 중") if v > p + .3 else ("warn", "느려지는 중") if v < p - .3 else ("mid", "비슷한 속도"))
    ig = g("igrea")
    v = pick(ig, 0)
    tile(it, "세계 실물경기 (해운 운임)", ig, "%", "철광석·석탄·곡물을 나르는 벌크선 운임으로 본 세계 원자재 수요예요. 평소 추세보다 몇 % 높은지로 나와요. 한국처럼 수출로 먹고사는 나라에 중요해요.", dal, dec=0, signed=True, bname="앞 달",
         state=None if v is None else ("good", "평소보다 활발") if v > 15 else ("warn", "평소보다 부진") if v < -15 else ("mid", "평소 수준"))
    core9(it, 9, 7, 8)
    # 4장
    it = chapter("4장", "통화·금융", "연준의 세 가지 무기는 기준금리, 연준 자산(풀면 QE·줄이면 QT), 그리고 점도표처럼 앞으로의 금리를 미리 알려 주는 포워드 가이던스예요. 돈이 풀리면 M2가 늘어 소비와 투자가 살아나지만, 지나치면 물가가 올라요.",
                 links=[["연준 점도표·회의 일정", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"]])
    for nm, s_ in (("美 기준금리", "rate_us"), ("韓 기준금리", "rate_kr")):
        ph = phase(g(s_))
        tile(it, nm, g(s_), "%", "인상이 이어지는 동안은 주식 비중을 줄이는 쪽으로 활용해요(11장)." + (" 목표 범위의 가운데 값이에요." if s_ == "rate_us" else ""), kb, dec=2, back=12, bname="1년 전",
             state=(ph[0], ph[1] + (" (%s에 움직임)" % ph[2] if ph[2] else "")))
    core9(it, 2, 1)
    so = g("soma")
    v, p = pick(so, 0), pick(so, 13)
    tile(it, "연준 보유 자산", so, "조 달러", "연준이 들고 있는 국채와 주택담보증권. 늘면 돈을 푸는 것(QE), 줄면 거둬들이는 것(QT)이에요.", "뉴욕 연은", dec=2, back=13, bname="3개월 전",
         state=None if v is None or p is None else ("good", "늘어나는 중 (돈 풀기)") if v - p > .02 else ("warn", "줄어드는 중 (QT)") if v - p < -.02 else ("mid", "거의 그대로"))
    for nm, r, sr in (("美 통화량 M2", yoy(g("m2_us")), "미국 연준"), ("韓 통화량 M2", yoy(g("m2_kr")), kb)):
        v = pick(r, 0)
        tile(it, nm, r, "%", "시중에 도는 돈이 1년 전보다 얼마나 늘었는지. 너무 빠르면 물가 압력이 돼요.", sr, signed=True, bname="앞 달",
             state=None if v is None else ("bad", "돈이 줄어드는 중") if v < 0 else ("mid", "천천히 늘어남") if v < 4 else ("mid", "보통 속도로 늘어남") if v <= 8 else ("warn", "빠르게 늘어남 → 물가 압력"))
    core9(it, 5)
    v, p = pick(g("gold"), 0), pick(g("gold"), 12)
    ch = None if not v or not p else (v / p - 1) * 100
    tile(it, "금", g("gold"), "달러", "실질금리와 반대로 움직이는 편이에요. 큰 숫자는 지금 값, 그래프는 월평균이에요.", "한국은행(월평균) · 지금 값은 한투", dec=0, back=12, bname="1년 전", live="GC=F",
         state=None if ch is None else ("mid", "1년 전과 비슷") if abs(ch) < 3 else ("mid", "1년 전보다 %.0f%% %s" % (abs(ch), "오름" if ch > 0 else "내림")))
    core9(it, 3)
    hk = [(t, round((x / dict(g("house_kr"))[p_] - 1) * 100, 1)) for t, x in g("house_kr") for p_ in ["%d%s" % (int(t[:4]) - 1, t[4:])] if p_ in dict(g("house_kr"))]
    v = pick(hk, 0)
    tile(it, "韓 실질 집값", hk, "%", "물가 상승분을 뺀 전국 집값이 1년 전보다 얼마나 변했는지. 0보다 낮으면 집값이 물가를 못 따라간 거예요. 나라끼리 비교하려고 만든 자료라 석 달쯤 늦어요.", "댈러스 연은 국제 주택가격 DB", signed=True, bname="앞 분기",
         state=None if v is None else ("mid", "물가보다 많이 오름") if v > .5 else ("warn", "물가를 못 따라감") if v < -.5 else ("mid", "물가만큼 움직임"))
    # 5장
    it = chapter("5장", "정부 재정", "재정은 정부의 가장 강력한 도구예요. 다만 미국은 빚이 많아 국채를 계속 찍어야 해서, 연준이 기준금리를 내려도 국채 금리는 잘 안 빠져요. 재무부의 분기 국채 발행 계획(QRA)이 그 방향을 미리 보여 줘요.",
                 links=[["재무부 국채 발행 계획 (QRA)", "https://home.treasury.gov/policy-issues/financing-the-government/quarterly-refunding"]])
    df = roll12(g("deficit"))
    v, p = pick(df, 0), pick(df, 12)
    tile(it, "美 재정수지 (12개월)", [(t, round(x / 1000, 2)) for t, x in df], "조 달러", "마이너스는 적자. 적자가 커지면 국채를 더 찍어야 해요.", "미국 재무부", dec=2, signed=True, bname="앞 달",
         state=None if v is None or p is None else ("warn", "1년 전보다 적자가 커짐") if v < p * 1.03 else ("good", "1년 전보다 적자가 줄어듦") if v > p * .97 else ("mid", "1년 전과 비슷한 적자"))
    db_ = g("debt")
    v, p = pick(db_, 0), pick(db_, 250)
    ch = None if not v or not p else (v / p - 1) * 100
    tile(it, "美 정부 부채", db_, "조 달러", "이 숫자가 늘어나는 속도가 국채 발행 부담이에요.", "미국 재무부", back=250, bname="1년 전",
         state=None if ch is None else ("warn", "1년에 %.0f%% — 빠르게 늘어남" % ch) if ch >= 6 else ("mid", "1년에 %.0f%% 늘어남" % ch) if ch > 0 else ("good", "줄어드는 중"))
    ru = dict(g("rate_us"))
    lastr = g("rate_us")[-1][1] if g("rate_us") else None
    tp = [(t, round(x - ru.get(t[:4] + t[5:7], lastr), 2)) for t, x in g("y10")] if lastr is not None else []
    v = pick(tp, 0)
    tile(it, "10년 국채 − 기준금리", tp, "%p", "기준금리보다 국채 금리가 얼마나 높은지. 기준금리를 내려도 이 차이가 벌어지면 시장이 국채 물량과 물가를 걱정한다는 뜻이에요.", "미국 재무부 · 한국은행", dec=2, back=250, bname="1년 전", signed=True,
         state=None if v is None else ("warn", "국채 금리가 많이 높음") if v > 1 else ("bad", "역전") if v < 0 else ("mid", "보통"))
    # 6장
    it = chapter("6장", "고용", "근로자는 물건을 만드는 사람이면서 소비자이고 세금 내는 사람이라, 고용은 경제의 엔진이에요. 미국에서는 비농업 고용이 가장 중요하고, 연준은 실업률로 과열과 침체를 판단해요.")
    nfp, ym = g("nfp_us"), lambda t: int(t[:4]) * 12 + int(t[4:])
    jobs = [(b[0], round((b[1] - a[1]) / 10, 1)) for a, b in zip(nfp, nfp[1:]) if ym(b[0]) - ym(a[0]) == 1]
    a3 = round(sum(x for _t, x in jobs[-3:]) / 3, 1) if len(jobs) >= 3 else None
    tile(it, "美 비농업 고용", jobs, "만 명", "한 달 동안 늘어난 일자리. 한 달치는 들쭉날쭉해서 3개월 평균을 같이 봐요.", ub, signed=True, bname="앞 달", note="3개월 평균 %s만 명" % pp(a3, 1) if a3 is not None else None,
         state=None if a3 is None else ("good", "탄탄함") if a3 >= 10 else ("mid", "완만하게 늘어남") if a3 >= 3 else ("warn", "거의 안 늘어남") if a3 >= 0 else ("bad", "줄어드는 중"))
    un = g("unemp_us")
    m3 = [sum(x for _t, x in un[k - 2:k + 1]) / 3 for k in range(2, len(un))]
    sahm = round(m3[-1] - min(m3[-13:]), 2) if len(m3) >= 13 else None
    tile(it, "美 실업률", un, "%", "3개월 평균이 최근 1년 저점보다 0.5%p 넘게 오르면 침체가 시작됐다고 보는 '삼의 법칙'이 유명해요.", ub, bname="앞 달", note="저점보다 %s%%p" % pp(sahm, 2) if sahm is not None else None,
         state=None if sahm is None else ("bad", "침체 신호 (0.5%p 넘게 상승)") if sahm >= .5 else ("warn", "조금씩 오르는 중") if sahm >= .3 else ("good", "안정"))
    def nowcast(nm, sid, core_sid, real, what):
        """아직 발표되지 않은 달의 물가 예측 (점선 = 실제 발표)"""
        r, rd = g(sid), dict(real)
        nx = next((t for t, _x in r if real and t > real[-1][0]), None)  # 달 초에는 두 달 치 예측이 같이 있다 → 다음에 발표될 달까지만
        r = [x for x in r if not nx or x[0] <= nx]
        v, prev = pick(r, 0), [(t, x) for t, x in real if r and t < r[-1][0]][-1:]
        d = round(v - prev[0][1], 2) if v is not None and prev else None
        cv = dict(g(core_sid)).get(r[-1][0]) if r else None
        tile(it, nm, r, "%", what + " 발표 전에 유가 같은 날마다의 가격으로 계산한 예측이에요(1년 전 대비). 평일마다 바뀌고, 그래프는 달마다 마지막 예측이에요.", "클리블랜드 연은 Inflation Nowcasting", dec=2, line=2.5,
             bname="앞 달 예측", note=" · ".join(filter(None, ["근원 %.2f%%" % cv if cv is not None else "", "%s에 갱신" % label(est_at["now"]) if est_at["now"] else ""])), second={"name": "실제 발표", "pts": [rd.get(t) for t, _x in r]},
             state=None if d is None else ("good", "낮아질 전망 (%s 실제 %.2f%%)" % (label(prev[0][0]), prev[0][1])) if d <= -.1 else ("warn", "높아질 전망 (%s 실제 %.2f%%)" % (label(prev[0][0]), prev[0][1])) if d >= .1
             else ("mid", "비슷할 전망 (%s 실제 %.2f%%)" % (label(prev[0][0]), prev[0][1])))

    # 7장
    it = chapter("7장", "물가", "물가는 잠깐 왔다 가는 게 아니라 경제에 늘 있는 성질이에요. 한번 오른 물가는 잘 내려가지 않아요. 적정선은 2~2.5% 정도로 보고, 생산자물가가 오르면 시차를 두고 소비자물가도 오르는 편이에요.")
    pr = yoy(g("ppi_us"))
    nowcast("美 CPI 예측 (다음 발표)", "now_cpi", "now_core", cu, "아직 나오지 않은 소비자물가를")
    nowcast("美 PCE 예측 (다음 발표)", "now_pce", "now_pce_core", g("pce"), "아직 나오지 않은 PCE 물가를")
    tile(it, "美 소비자물가 (CPI)", cu, "%", "소비자가 사는 물건과 서비스 가격, 1년 전 대비.", ub, bname="앞 달", line=2.5, state=zone(pick(cu, 0)))
    tile(it, "美 근원 CPI", core, "%", "들쭉날쭉한 식품과 에너지를 뺀 물가. 흐름을 보기에 더 좋아요.", ub, bname="앞 달", line=2.5, state=zone(pick(core, 0)))
    tile(it, "美 생산자물가 (PPI)", pr, "%", "기업이 받는 가격. 소비자물가보다 먼저 움직이는 편이에요.", ub, bname="앞 달",
         state=None if not pr or not cu else ("warn", "CPI보다 높음 → 물가 압력") if pr[-1][1] > cu[-1][1] + .3 else ("good", "CPI보다 낮음 → 압력 완화") if pr[-1][1] < cu[-1][1] - .3 else ("mid", "CPI와 비슷"))
    for nm, s_, h in (("美 PCE 물가", "pce", "연준이 목표(2%)로 삼는 물가예요. CPI보다 넓은 소비를 담고, 사람들이 싼 물건으로 갈아타는 것도 반영해요."),
                      ("美 근원 PCE", "pce_core", "식품과 에너지를 뺀 PCE. 연준이 금리를 정할 때 가장 눈여겨보는 물가예요.")):
        tile(it, nm, g(s_), "%", h, "미국 상무부 · 댈러스 연은 집계", bname="앞 달", line=2.5, state=zone(pick(g(s_), 0)))
    tile(it, "美 절사평균 PCE", g("pce_trim"), "%", "품목 가운데 너무 많이 오르거나 내린 것을 빼고 낸 PCE. 한두 품목에 흔들리지 않는 물가의 큰 줄기를 봐요.", dal, bname="앞 달", line=2.5, state=zone(pick(g("pce_trim"), 0)))
    core9(it, 4)
    sh, wt = g("shale"), pick(g("wti"), 0)
    v = pick(sh, 0)
    tile(it, "셰일 손익분기 유가", sh, "달러", "미국 셰일 업체가 새 유정을 팔아 남기려면 필요한 WTI 유가(업체 설문 평균). 유가가 이보다 낮으면 새로 파지 않아 공급이 줄고, 유가의 바닥 역할을 하는 편이에요.", dal + " 에너지 설문 (해마다 1분기)", dec=0, bname="작년",
         note="WTI 월평균 %.0f달러" % wt if wt is not None else None,
         state=None if v is None or wt is None else ("warn", "유가가 더 낮음 → 공급 줄 수 있음") if wt < v - 2 else ("mid", "유가가 더 높음 → 공급 늘 여지") if wt > v + 2 else ("mid", "유가와 비슷"))
    tile(it, "韓 소비자물가", ck, "%", "1년 전 대비. 한국은행 목표는 2%예요.", kb, bname="앞 달", line=2.5, state=zone(pick(ck, 0)))
    # 8장
    it = chapter("8장", "소프트 지표 (심리)", "경제는 사람이 움직여요. 설문으로 묻는 심리 지표는 숫자로 드러나기 전의 분위기 변화를 먼저 보여 줘요. 특히 기대인플레이션은 중요한 선행지표예요.", quotes=[["공포 지표", ["^VIX"]]],
                 links=[["CNN 공포·탐욕지수", "https://edition.cnn.com/markets/fear-and-greed"], ["ISM 제조업 PMI", "https://www.ismworld.org/supply-management-news-and-reports/reports/ism-pmi-reports/"]])
    rl = dict(g("real10"))
    be = [(t, round(x - rl[t], 2)) for t, x in g("y10") if t in rl]
    tile(it, "美 기대인플레이션", be, "%", "10년 국채 금리에서 물가연동국채 금리를 뺀 값. 시장이 보는 앞으로 10년 평균 물가예요.", "미국 재무부", dec=2, back=63, bname="3개월 전", line=2.5, state=zone(pick(be, 0)))
    tile(it, "韓 기대인플레이션", g("bei_kr"), "%", "소비자에게 물은 앞으로 1년 물가 예상이에요.", kb, bname="앞 달", line=2.5, state=zone(pick(g("bei_kr"), 0)))
    fg = g("fg")
    v = pick(fg, 0)
    tile(it, "공포·탐욕지수 (CNN)", fg, "", "미국 증시의 심리를 0(극단적 공포)~100(극단적 탐욕)으로 나타내요. 남들이 무서워할 때와 들떠 있을 때를 알아보는 데 써요. 극단에 오래 머물기도 해서, 이것만으로 사고팔지는 않아요.", "CNN", dec=0, back=5, bname="1주 전", line=50,
         state=None if v is None else feargreed.word(v))
    if fg and fgp:
        chapters[-1]["fg"] = fgp
    tm = g("tmos")
    v = pick(tm, 0)
    tile(it, "美 제조업 심리 (텍사스)", tm, "", "댈러스 연은 설문의 전반적 경기 지수. 뉴욕 설문과 같이 오르내리면 더 믿을 만한 신호로 봐요. 0보다 크면 좋아졌다는 회사가 더 많아요.", dal, signed=True, bname="앞 달",
         state=None if v is None else ("good", "좋아졌다는 회사가 많음") if v > 0 else ("warn", "나빠졌다는 회사가 많음"))
    em = g("empire")
    v = pick(em, 0)
    tile(it, "美 제조업 심리 (뉴욕)", em, "", "PMI와 비슷한 뉴욕 연은 설문이에요. 0보다 크면 좋아졌다는 회사가 더 많아요. 위로 돌아서면 새 주문이 늘고 재고가 준다는 뜻이에요.", "뉴욕 연은", signed=True, bname="앞 달",
         state=None if v is None else ("good", "좋아졌다는 회사가 많음") if v > 0 else ("warn", "나빠졌다는 회사가 많음"))
    for nm, s_, h in (("韓 소비자심리", "ccsi", "100보다 크면 평소보다 낙관적이에요."), ("韓 기업심리", "bsi", "모든 산업의 기업에 물은 값. 100보다 크면 평소보다 낙관적이에요.")):
        v = pick(g(s_), 0)
        tile(it, nm, g(s_), "", h, kb, bname="앞 달", line=100, state=None if v is None else ("good", "평소보다 낙관") if v > 100 else ("warn", "평소보다 비관"))
    # 10장
    chapter("10장", "산업·기업", "큰 그림(탑다운)에 산업과 기업 실적(바텀업)을 더하면 전략이 단단해져요. 데이터센터를 굴리는 하이퍼스케일러가 AI 슈퍼사이클의 중심이에요. 2차전지는 리튬 값이 떨어지면 비싸게 사 둔 재고에서 손실이 나고 판매가도 내려가서, 리튬이 오를 때 주가도 오르는 편이에요.",
            quotes=[["하이퍼스케일러 (MAMAT)", ["MSFT", "AMZN", "META", "GOOGL", "TSLA"]], ["반도체", ["^SOX", "005930.KS", "000660.KS"]],
                    ["리튬·2차전지·전기차", ["LIT", "373220.KS", "006400.KS", "247540.KQ", "086520.KQ", "066970.KS", "161390.KS"]]])
    pu, pk = phase(g("rate_us")), phase(g("rate_kr"))
    now_ = [["美 금리", pu[0], pu[1]], ["韓 금리", pk[0], pk[1]]]
    if ey:
        now_.append(["韓 수출", "good" if ey[-1][1] > 0 else "bad", "%s%%" % pp(ey[-1][1], 0)])
    if a3 is not None:
        now_.append(["美 고용", "good" if a3 >= 10 else "mid" if a3 >= 3 else "warn" if a3 >= 0 else "bad", "월평균 %s만 명" % pp(a3, 1)])
    if cu:
        now_.append(["美 물가", zone(cu[-1][1])[0], "%.1f%%" % cu[-1][1]])
    if fg:
        x = feargreed.word(fg[-1][1])
        now_.append(["美 증시 심리", x[0], "%.0f %s" % (fg[-1][1], x[1])])
    up = [n_ for n_, x in (("미국", pu), ("한국", pk)) if x[1] == "인상기"]
    dn = [n_ for n_, x in (("미국", pu), ("한국", pk)) if x[1] == "인하기"]
    say = ("·".join(up) + "이 금리를 올리는 중이에요. 메모의 원칙은 '인상이 진행될 때는 주식 노출을 줄인다'예요. 연금 계좌를 볼 때도 같이 떠올려 보세요." if up else
           "·".join(dn) + "이 금리를 내리는 중이에요. 메모의 '인상기에는 주식 노출을 줄인다'는 원칙이 적용되는 때는 아니에요." if dn else "미국과 한국 모두 최근 6개월 금리를 움직이지 않았어요.")
    return {"ok": True, "firms": firms, "chapters": chapters, "now": now_, "say": say, "errors": errs, "at": at, "next": nxt, "count": n, "key": bool(ecos_key())}


def write(data):
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.ECON = %s;\n" % json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    os.replace(tmp, OUT_JS)


def handle(req):
    import market
    n = refresh(market.curl, force=req.get("sub") == "refresh")
    data = build()
    data["fetched"] = n
    write(data)
    return {"ok": True, "data": data}


if __name__ == "__main__":
    if "--history" in sys.argv:  # 옛날 자료를 한 번에 다 채우기
        import market
        sys.exit("못 받은 것 %d건" % k if (k := history(market.curl, 600)) else 0)
    r = handle({"sub": "refresh" if "--force" in sys.argv else "view"})["data"]
    for c in r["chapters"]:
        print("==", c["no"], c["title"])
        for x in c["items"]:
            print("  ", "[핵심 %s]" % x["no"] if x["no"] else "", x["name"], x.get("value"), x.get("unit"), x.get("asof"), "|", x.get("state"), "|", x.get("note"))
    print(r["now"], r["say"])
    print("못 받은 것:", r["errors"] or "없음")
