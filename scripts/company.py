"""투자 탭 종목 상세 '실적·공시' (국내 상장 회사)와 새 공시 알림

- 실적: 한투 '종목추정실적' — 최근 3년 실적 + 증권사 추정 2년. 거기에 없는 종목은 OpenDART 사업보고서(3년)로 계산.
- 공시: OpenDART 최근 1년. 임원·주요주주의 지분 보고와 계열사 내부거래는 너무 잦아 뺀다.
- 키: keys.env 의 OPENDART_API_KEY (무료, https://opendart.fss.or.kr). 없어도 한투 실적은 보인다.
- 새 공시 알림: 예약 실행(update.py)이 평일 7~20시에 30분마다 확인. 처음 보는 종목은 지금까지의 공시를 '본 것'으로만 적어 둔다.
- 저장: data/company-cache.json (다시 받을 수 있는 자료), 알린 공시는 gallery.db 의 alert_sig (code='dart')
- 화면 요청: 앱 → admin.py op "company"
"""
import io
import json
import os
import re
import subprocess
import time
import zipfile
from datetime import timedelta
from urllib.parse import urlencode
from xml.etree import ElementTree

import common
import kis
import pricealert
from common import DATA_DIR, load_json, mac_notify, now_kst, save_json

API = "https://opendart.fss.or.kr/api/"
VIEWER = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
CORPS = os.path.join(DATA_DIR, "dart-corps.json")
CACHE = os.path.join(DATA_DIR, "company-cache.json")
CURL = "/usr/bin/curl" if os.path.exists("/usr/bin/curl") else "curl"
FIN_TTL, DISC_TTL, CORP_TTL = 86400, 1800, 7 * 86400
SHOW = 8
# 지분 보고, 증권사가 날마다 내는 발행 서류, 계열사끼리의 정기 거래(특수관계인…, 동일인등출자계열회사…)
SKIP = re.compile(r"임원|최대주주등소유주식|증권발행실적|일괄신고|투자설명서|^(\[[^\]]*\])*\s*(특수관계인|동일인등출자계열회사)")
_KR = re.compile(r"^\d{5}[0-9A-Z]\.(KS|KQ)$").match
# 재무제표 계정: (표준 계정 ID들, 이름들, 들어 있는 표)
ACCOUNTS = {
    "sales": (("ifrs-full_Revenue", "ifrs-full_SalesRevenue", "dart_OperatingRevenue"), ("매출액", "매출", "영업수익", "수익"), ("IS", "CIS")),
    "op": (("dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"), ("영업이익", "영업손익"), ("IS", "CIS")),
    "net": (("ifrs-full_ProfitLoss",), ("당기순이익", "당기순손익", "연결당기순이익"), ("IS", "CIS")),
    "net_own": (("ifrs-full_ProfitLossAttributableToOwnersOfParent",), (), ("IS", "CIS")),
    "debt": (("ifrs-full_Liabilities",), ("부채총계",), ("BS",)),
    "eq": (("ifrs-full_Equity",), ("자본총계",), ("BS",)),
    "eq_own": (("ifrs-full_EquityAttributableToOwnersOfParent",), (), ("BS",)),
}


class DartError(RuntimeError):
    pass


def dart_key():
    import realestate
    k = realestate.keys()
    return os.environ.get("OPENDART_API_KEY") or k.get("OPENDART_API_KEY") or k.get("OPENDART_KEY") or ""  # 짧은 이름으로 적어도 읽음


# ---------------------------------------------------------------- OpenDART
def _get(path, key, params=None, timeout=15):
    """응답 그대로(bytes). 키가 든 주소는 명령줄에 남지 않게 표준입력으로 넘긴다."""
    url = API + path + "?" + urlencode(dict(params or {}, crtfc_key=key))
    r = subprocess.run([CURL, "-sS", "--fail", "--compressed", "--max-time", str(timeout), "-K", "-"],
                       input=('url = "%s"\n' % url).encode(), capture_output=True)
    if r.returncode != 0:
        raise DartError("OpenDART에 연결하지 못했어요 (%s)" % r.returncode)
    return r.stdout


def _json(path, key, params):
    try:
        d = json.loads(_get(path, key, params).decode("utf-8"))
    except ValueError:
        raise DartError("OpenDART 응답을 읽지 못했어요")
    st = str(d.get("status") or "")
    if st not in ("000", "013"):  # 013 = 자료 없음
        raise DartError("OpenDART: %s" % (str(d.get("message") or "")[:80] or "오류 " + st))
    return d


def corps(key):
    """{종목코드: 회사 고유번호}. 일주일에 한 번 받고, 새로 받지 못하면 지난 목록을 쓴다."""
    old = load_json(CORPS, {}) or {}
    if old.get("v") and time.time() - old.get("at", 0) < CORP_TTL:
        return old["v"]
    try:
        raw = _get("corpCode.xml", key, timeout=40)
        if raw[:2] != b"PK":
            m = re.search(r"<message>(.*?)</message>", raw.decode("utf-8", "ignore"))
            raise DartError("OpenDART: %s" % (m.group(1)[:80] if m else "회사 목록을 받지 못했어요"))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            root = ElementTree.fromstring(z.read(z.namelist()[0]))
        v = {}
        for x in root.iter("list"):
            s, c = (x.findtext("stock_code") or "").strip(), (x.findtext("corp_code") or "").strip()
            if s and c:
                v[s] = c
        if not v:
            raise DartError("OpenDART 회사 목록이 비어 있어요")
    except (DartError, zipfile.BadZipFile, ElementTree.ParseError) as e:
        if old.get("v"):
            return old["v"]
        raise e if isinstance(e, DartError) else DartError("OpenDART 회사 목록을 읽지 못했어요")
    save_json(CORPS, {"at": time.time(), "v": v})
    return v


def _corp(key, sym):
    v = corps(key)
    return v.get(sym[:6]) or v.get(sym[:5] + "0")  # 우선주는 보통주 회사로


def disclosures(key, corp, days=365, pages=3, limit=SHOW):
    """최근 공시 [{"t": 제목, "d": 날짜, "who": 낸 곳, "no": 접수번호}] (새것부터)"""
    out, now = [], now_kst()
    for page in range(1, pages + 1):
        d = _json("list.json", key, {"corp_code": corp, "bgn_de": (now - timedelta(days=days)).strftime("%Y%m%d"), "end_de": now.strftime("%Y%m%d"),
                                     "last_reprt_at": "Y", "sort": "date", "sort_mth": "desc", "page_no": page, "page_count": 100})
        for x in d.get("list") or []:
            title = " ".join(str(x.get("report_nm") or "").split())
            if re.match(r"^\d{14}$", str(x.get("rcept_no") or "")) and title and not SKIP.search(title):
                out.append({"t": title, "d": str(x.get("rcept_dt") or ""), "who": str(x.get("flr_nm") or ""), "no": x["rcept_no"]})
        if len(out) >= limit or page >= int(d.get("total_page") or 1):
            break
    return out[:limit]


def _num(v):
    s = str(v or "").strip().replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    try:
        n = float(s.strip("()"))
    except ValueError:
        return None
    return -n if neg else n


def _name(s):
    """'Ⅰ. 매출액(수익)' → '매출액'"""
    s = re.sub(r"\(.*?\)|\s", "", str(s or ""))
    return re.sub(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX0-9]+\.", "", s)


def _pick(rows, k):
    ids, names, tables = ACCOUNTS[k]
    rows = [r for r in rows if r.get("sj_div") in tables and _num(r.get("thstrm_amount")) is not None]
    for i in ids:  # 표준 계정 ID가 먼저, 없으면 이름으로
        for r in rows:
            if r.get("account_id") == i:
                return r
    for n in names:
        for r in rows:
            if _name(r.get("account_nm")) == n:
                return r
    return None


def _div(a, b):
    return round(a / b * 100, 1) + 0.0 if a is not None and b and b > 0 else None


def dart_years(rows, year):
    """전체 재무제표 한 건(당기·전기·전전기) → 해마다 {y, sales, op, net(억원), roe, debt(%)}"""
    got = {k: _pick(rows, k) for k in ACCOUNTS}
    if not (got["sales"] or got["op"]):
        return []
    out = []
    for back, col in ((2, "bfefrmtrm_amount"), (1, "frmtrm_amount"), (0, "thstrm_amount")):
        v = {k: _num(r.get(col)) if r else None for k, r in got.items()}
        if v["sales"] is None and v["op"] is None:
            continue
        own = v["net_own"] is not None and v["eq_own"] is not None
        eok = lambda x: None if x is None else round(x / 1e8, 1)  # noqa: E731
        out.append({"y": str(year - back), "sales": eok(v["sales"]), "op": eok(v["op"]), "net": eok(v["net_own"] if v["net_own"] is not None else v["net"]),
                    "roe": _div(v["net_own"], v["eq_own"]) if own else _div(v["net"], v["eq"]), "debt": _div(v["debt"], v["eq"])})
    return out


def dart_fin(key, corp):
    year = now_kst().year
    for y in (year - 1, year - 2):  # 연초에는 지난해 사업보고서가 아직 없다
        for fs in ("CFS", "OFS"):
            d = _json("fnlttSinglAcntAll.json", key, {"corp_code": corp, "bsns_year": y, "reprt_code": "11011", "fs_div": fs})
            ys = dart_years(d.get("list") or [], y)
            if ys:
                return {"src": "dart", "years": ys, "note": "%d년 사업보고서 · %s" % (y, "연결" if fs == "CFS" else "별도")}
    return None


def quarter_op(key, sym, years=None):
    """최근 3년(또는 years 해와 그 전해) 분기 영업이익(억원) [(2026Q3, 값)] — 4분기는 연간에서 3분기까지의 합을 뺀 값"""
    corp, y0, out = _corp(key, sym), now_kst().year, {}
    for y in years or (y0 - 1, y0):  # 보고서마다 지난해 같은 기간 값도 들어 있다
        got = {}
        for rc in ("11013", "11012", "11014", "11011"):
            rows = _json("fnlttSinglAcnt.json", key, {"corp_code": corp, "bsns_year": y, "reprt_code": rc}).get("list") or []
            for fs in ("CFS", "OFS"):
                r = next((x for x in rows if x.get("fs_div") == fs and x.get("sj_div") == "IS" and _name(x.get("account_nm")) in ACCOUNTS["op"][1]), None)
                if r:
                    got[rc] = r
                    break
        for yy, col in ((y - 1, "frmtrm"), (y, "thstrm")):
            v = {rc: _num(r.get(col + "_amount")) for rc, r in got.items()}
            for k, rc in enumerate(("11013", "11012", "11014"), 1):
                if v.get(rc) is not None:
                    out["%dQ%d" % (yy, k)] = v[rc]
            nine = _num(got["11014"].get(col + "_add_amount")) if "11014" in got else None
            if v.get("11011") is not None and nine is not None:
                out["%dQ4" % yy] = v["11011"] - nine
    if not out:
        raise DartError("분기 영업이익 자료 없음")
    return [(t, round(x / 1e8, 1)) for t, x in sorted(out.items())]


# ---------------------------------------------------------------- 한투 종목추정실적
def kis_fin(d):
    """응답 → 해마다 값. 비율은 10배로 오므로 나눈다. 없는 종목이면 None"""
    a, b, t = d.get("output2") or [], d.get("output3") or [], d.get("output4") or []
    if len(a) < 5 or not t:
        return None
    ten = lambda r, i: None if kis._num(r.get(i)) is None else round(kis._num(r.get(i)) / 10, 1)  # noqa: E731
    out = []
    for n, x in enumerate(t, 1):
        dt, i = str(x.get("dt") or ""), "data%d" % n
        sales = kis._num(a[0].get(i))
        if not re.match(r"^\d{4}", dt) or not sales:
            continue
        y = {"y": dt[:4], "e": "E" in dt.upper(), "sales": sales, "op": kis._num(a[2].get(i)), "net": kis._num(a[4].get(i))}
        if len(b) == 8:  # EBITDA·EPS·EPS 증감·PER·EV/EBITDA·ROE·부채비율·이자보상배율
            y.update(per=ten(b[3], i) or None, roe=ten(b[5], i), debt=ten(b[6], i))
        out.append(y)
    if not out:
        return None
    est = str((d.get("output1") or {}).get("estdate") or "")
    return {"src": "kis", "years": out, "note": "추정 %s-%s-%s" % (est[:4], est[4:6], est[6:8]) if re.match(r"^\d{8}$", est) else ""}


def fetch_kis(sym):
    key, secret, _ = kis.credentials()
    if not key or not common.settings()["source_kis"]:
        return None
    k = kis.Kis(key, secret)
    for code in dict.fromkeys((sym[:6], sym[:5] + "0")):
        r = kis_fin(k.get("/uapi/domestic-stock/v1/quotations/estimate-perform", "HHKST668300C0", {"SHT_CD": code})[0])
        if r:
            for y in r["years"] if code != sym[:6] else ():
                y.pop("per", None)  # 우선주는 주가가 달라 보통주 PER이 맞지 않는다
            return r
    return None


# ---------------------------------------------------------------- 화면 요청
def view(sym):
    """{"fin", "disc", "errs", "key"}: 저장해 둔 것이 오래됐으면 새로 받는다. 못 받으면 지난 자료를 그대로."""
    if not _KR(sym or ""):
        return {"ok": False, "error": "국내 종목만 볼 수 있어요"}
    key, now = dart_key(), time.time()
    x = (load_json(CACHE, {}) or {}).get(sym) or {}
    errs, new = [], {}
    if now - x.get("fin_at", 0) >= FIN_TTL or (key and not x.get("fin") and not x.get("fin_key")):
        fin, failed = None, False
        try:
            fin = fetch_kis(sym)
        except Exception as e:  # noqa: BLE001
            failed = True
            errs.append("한투 실적: %s" % str(e)[:80])
        if not fin and key:
            try:
                corp = _corp(key, sym)
                fin = dart_fin(key, corp) if corp else None
            except DartError as e:
                failed = True
                errs.append(str(e))
        if fin or not failed and (key or not x.get("fin")):  # 키를 뺐다고 전에 받은 실적을 지우지 않게
            new.update(fin=fin, fin_at=now, fin_key=bool(key))
    if key and now - x.get("disc_at", 0) >= DISC_TTL:
        try:
            corp = _corp(key, sym)
            new.update(disc=disclosures(key, corp) if corp else [], disc_at=now)
        except DartError as e:
            if str(e) not in errs:
                errs.append(str(e))
    if new:
        x = dict(x, **new)
        cache = load_json(CACHE, {}) or {}
        cache[sym] = x
        save_json(CACHE, cache)
    return {"ok": True, "company": {"s": sym, "fin": x.get("fin"), "disc": x.get("disc") if key else None, "errs": errs, "key": bool(key)}}


def handle(req):
    return view(str(req.get("symbol", "")))


# ---------------------------------------------------------------- 새 공시 알림 (예약 실행)
def notify_new(watch, online=lambda: True):
    """관심종목(국내)의 새 공시를 맥 알림으로. 할 일이 없으면 "", 했으면 기록할 한 줄"""
    key, now = dart_key(), now_kst()
    names = {s: n for s, n in pricealert._names({"kr": watch.get("kr")}).items() if _KR(s)}
    if not key or not names or not common.settings()["alert_dart"] or now.weekday() >= 5 or not 7 <= now.hour < 20 or not online():
        return ""
    c, new, bad = pricealert._con(), [], []
    try:
        for sym, name in names.items():
            try:
                corp = _corp(key, sym)
                items = disclosures(key, corp, days=7, pages=2, limit=100) if corp else []
            except DartError as e:
                bad.append(str(e))
                break  # 키나 연결 문제면 다른 종목도 마찬가지
            seen = set(r[0] for r in c.execute("SELECT d FROM alert_sig WHERE sym=? AND code='dart'", (sym,)))
            fresh = [x for x in items if x["no"] not in seen]
            if not seen:  # 처음: 지금까지의 공시는 알리지 않고 적어만 둠
                c.executemany("INSERT OR IGNORE INTO alert_sig VALUES (?,'dart',?,?)", [(sym, d, pricealert._now()) for d in ["start"] + [x["no"] for x in fresh]])
                c.commit()
            else:
                new += [(sym, name, x) for x in fresh]
        if new:
            text = " / ".join("%s: %s" % (n, x["t"]) for _, n, x in new[:3]) + (" 외 %d건" % (len(new) - 3) if len(new) > 3 else "")
            if mac_notify(text, "새 공시 %d건" % len(new)):
                c.executemany("INSERT OR IGNORE INTO alert_sig VALUES (?,'dart',?,?)", [(s, x["no"], pricealert._now()) for s, _, x in new])
                c.commit()
        return "새 공시 %d건%s%s" % (len(new), " · " + text if new else "", " · " + "; ".join(bad) if bad else "") if new or bad else ""
    finally:
        c.close()
