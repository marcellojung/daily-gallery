"""투자 탭 '부동산': 아파트 실거래가(매매·전월세) · 관심단지 · 실거래 지수 · 부동산원 주간 지수

출처 (모두 무료, 키 필요)
- 국토교통부 아파트 매매 실거래가 상세 자료 / 아파트 전월세 실거래가 자료 (공공데이터포털 data.go.kr)
  시군구(LAWD_CD 5자리)와 계약 연월(DEAL_YMD)로 조회. 거래 신고는 계약 뒤 30일 안이라 이번 달·지난달은 자주 다시 받는다.
- 한국부동산원 R-ONE 부동산통계 Open API: 주간 아파트 매매가격지수 (키 없으면 건너뜀)
매물·호가는 공식 공개 API가 없어서(네이버 부동산 등은 비공개) 싣지 않는다.

키: 앱 폴더의 keys.env (git에 안 올라감)
    DATA_GO_KR_KEY=공공데이터포털 일반 인증키(Decoding 값)
    REB_KEY=한국부동산원 R-ONE 인증키 (선택)
관심 지역·단지: realestate.json  {"regions": ["11680"], "complexes": [{"lawd": "11680", "seq": "11680-123", "name": "은마"}]}
기록: data/market.db 의 re_trade(매매) · re_rent(전월세) · re_meta 표. 화면용: data/realestate-data.js

    python3 scripts/realestate.py             # 갱신(주기가 지났으면)
    python3 scripts/realestate.py --force     # 지금 다시 받기
    python3 scripts/realestate.py check       # 키·조회 점검
"""
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import timedelta
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import osdep  # noqa: E402
import common  # noqa: E402
from common import DATA_DIR, ROOT, load_json, now_kst, save_json  # noqa: E402

KEYS_ENV = os.path.join(ROOT, "keys.env")
WATCH = os.path.join(ROOT, "realestate.json")
DB = os.path.join(DATA_DIR, "market.db")
OUT_JS = os.path.join(DATA_DIR, "realestate-data.js")
LOG = os.path.join(DATA_DIR, "realestate.log")
SIGUNGU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "re-sigungu.json")  # [코드, 시도, 시군구] (budongsan-api, MIT)
API = "https://apis.data.go.kr/1613000/"
TRADE = API + "RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
RENT = API + "RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
REB = "https://www.reb.or.kr/r-one/openapi/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
PY = 3.3058  # ㎡ → 평

SCHEMA = """
CREATE TABLE IF NOT EXISTS re_trade (
  k TEXT PRIMARY KEY, lawd TEXT, seq TEXT, apt TEXT, umd TEXT, area REAL, floor INTEGER, price INTEGER,
  ymd TEXT, dong TEXT, built INTEGER, cancel TEXT, cancel_day TEXT, how TEXT, rgst TEXT, seen TEXT);
CREATE INDEX IF NOT EXISTS re_trade_apt ON re_trade (lawd, seq, apt, ymd);
CREATE TABLE IF NOT EXISTS re_rent (
  k TEXT PRIMARY KEY, lawd TEXT, seq TEXT, apt TEXT, umd TEXT, area REAL, floor INTEGER, deposit INTEGER, monthly INTEGER,
  ymd TEXT, built INTEGER, kind TEXT, term TEXT, seen TEXT);
CREATE INDEX IF NOT EXISTS re_rent_apt ON re_rent (lawd, apt, ymd);
CREATE TABLE IF NOT EXISTS re_meta (k TEXT PRIMARY KEY, v TEXT);
"""


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_kst().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def keys():
    out = {}
    try:
        for line in open(KEYS_ENV, encoding="utf-8"):
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.+?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    except OSError:
        pass
    for k in ("DATA_GO_KR_KEY", "REB_KEY"):
        if os.environ.get(k):
            out[k] = os.environ[k]
    return out


def sigungu():
    try:
        return json.load(open(SIGUNGU, encoding="utf-8"))
    except (OSError, ValueError):
        return []


SIDO = {"충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북",
        "경상남도": "경남", "경기도": "경기", "강원도": "강원", "강원특별자치도": "강원", "제주특별자치도": "제주", "세종특별자치시": "세종"}


def region_name(code):
    for c, sido, sgg in sigungu():
        if c == code:
            short = SIDO.get(sido) or sido[:2]
            return sgg if short == "세종" else short + " " + sgg
    return code


def load_watch():
    w = load_json(WATCH, None)
    if not isinstance(w, dict):
        w = {"regions": [], "complexes": []}
    w["regions"] = [r for r in w.get("regions") or [] if re.match(r"^\d{5}$", str(r))]
    w["complexes"] = [c for c in w.get("complexes") or [] if isinstance(c, dict) and c.get("lawd") and c.get("name")]
    return w


def save_watch(w):
    save_json(WATCH, w)


def curl(url, timeout=20):
    r = subprocess.run([osdep.CURL, "-sS", *osdep.GZ, "--max-time", str(timeout), "-A", UA, "-w", "\n%{http_code}", url],
                       capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:140]))
    body, _, code = r.stdout.decode("utf-8", "ignore").rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError("HTTP %s %s" % (code, re.sub(r"<[^>]+>", " ", body)[:120].strip()))
    return body


def _svc_key(k):
    return k if "%" in k else quote(k, safe="")  # 'Encoding' 키를 넣었어도 그대로


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def molit(url, lawd, ym, key):
    """국토부 실거래 API 한 달치 → [item dict]"""
    items, page = [], 1
    while True:
        body = curl("%s?serviceKey=%s&LAWD_CD=%s&DEAL_YMD=%s&pageNo=%d&numOfRows=1000" % (url, _svc_key(key), lawd, ym, page))
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            raise RuntimeError("응답을 읽지 못했어요: " + re.sub(r"\s+", " ", body)[:120])
        code = (root.findtext(".//resultCode") or root.findtext(".//returnReasonCode") or "").strip()
        msg = (root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or "").strip()
        if code not in ("000", "00", ""):
            raise RuntimeError("%s %s" % (code, msg))
        got = [dict((c.tag, (c.text or "").strip()) for c in it) for it in root.iter("item")]
        items += got
        total = int(_num(root.findtext(".//totalCount")) or 0)
        if not got or len(items) >= total or page >= 10:
            break
        page += 1
    return items


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.executescript(SCHEMA)
    return c


def meta(c, k, default=None):
    r = c.execute("SELECT v FROM re_meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def set_meta(c, k, v):
    c.execute("INSERT OR REPLACE INTO re_meta (k, v) VALUES (?, ?)", (k, str(v)))


def _ymd(it):
    try:
        return "%04d-%02d-%02d" % (int(it.get("dealYear")), int(it.get("dealMonth")), int(it.get("dealDay")))
    except (TypeError, ValueError):
        return ""


def save_trades(c, lawd, items, seen):
    n = 0
    for it in items:
        price = _num(it.get("dealAmount"))
        area = _num(it.get("excluUseAr"))
        if price is None or area is None:
            continue
        apt = html.unescape(it.get("aptNm") or "").strip()
        seq = it.get("aptSeq") or ""
        ymd = _ymd(it)
        floor = int(_num(it.get("floor")) or 0)
        k = "|".join([lawd, seq or apt, ymd, str(area), str(floor), str(int(price)), it.get("aptDong") or ""])
        cur = c.execute("INSERT OR IGNORE INTO re_trade VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (k, lawd, seq, apt, it.get("umdNm") or "", area, floor, int(price), ymd, it.get("aptDong") or "",
                         int(_num(it.get("buildYear")) or 0), (it.get("cdealType") or "").strip(), (it.get("cdealDay") or "").strip(),
                         (it.get("dealingGbn") or "").strip(), (it.get("rgstDate") or "").strip(), seen))
        n += cur.rowcount
        if (it.get("cdealType") or "").strip():  # 해제 신고가 나중에 붙음
            c.execute("UPDATE re_trade SET cancel=?, cancel_day=? WHERE k=?", ((it.get("cdealType") or "").strip(), (it.get("cdealDay") or "").strip(), k))
    return n


def save_rents(c, lawd, items, seen):
    n = 0
    for it in items:
        dep, area = _num(it.get("deposit")), _num(it.get("excluUseAr"))
        if dep is None or area is None:
            continue
        apt = html.unescape(it.get("aptNm") or "").strip()
        ymd = _ymd(it)
        mon = int(_num(it.get("monthlyRent")) or 0)
        floor = int(_num(it.get("floor")) or 0)
        k = "|".join([lawd, apt, ymd, str(area), str(floor), str(int(dep)), str(mon)])
        cur = c.execute("INSERT OR IGNORE INTO re_rent VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (k, lawd, it.get("aptSeq") or "", apt, it.get("umdNm") or "", area, floor, int(dep), mon, ymd,
                         int(_num(it.get("buildYear")) or 0), (it.get("contractType") or "").strip(), (it.get("contractTerm") or "").strip(), seen))
        n += cur.rowcount
    return n


def months_back(n):
    d = now_kst().replace(day=1)
    out = []
    for _ in range(n):
        out.append(d.strftime("%Y%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    return out


def refresh_region(c, lawd, key, months, errors):
    """이번 달·지난달은 늘, 그 전 달은 아직 안 받았거나 7일 지났으면 받는다. 이미 DB에 있는 거래는 건너뜀(INSERT OR IGNORE).
    반환: (새로 신고된 매매 수, 처음 받은 지역이면 그때 쌓은 매매 수)"""
    first = meta(c, "init:" + lawd) is None  # 처음 받는 지역은 '새 거래'로 치지 않음
    seen = "" if first else now_kst().isoformat(timespec="seconds")
    new = 0
    for i, ym in enumerate(months_back(months)):
        mk = "got:%s:%s" % (lawd, ym)
        last = float(meta(c, mk, 0) or 0)
        if i >= 2 and time.time() - last < 7 * 86400:
            continue
        try:
            new += save_trades(c, lawd, molit(TRADE, lawd, ym, key), seen)
            if i < 3:  # 전월세는 최근 석 달만
                save_rents(c, lawd, molit(RENT, lawd, ym, key), seen)
            set_meta(c, mk, time.time())
            c.commit()
        except Exception as e:  # noqa: BLE001
            errors.append("%s %s: %s" % (region_name(lawd), ym, str(e)[:100]))
            if "SERVICE_KEY" in str(e) or "30 " in str(e)[:4] or "인증" in str(e):
                break
        time.sleep(0.15)
    if first:
        set_meta(c, "init:" + lawd, time.time())
        return 0, new
    return new, 0


# ---------------------------------------------------------------- 한국부동산원 R-ONE 주간 지수 (선택)
REB_WEEKLY = "T244183132827305"  # (주) 매매가격지수 — 주간아파트동향(아파트만 조사라 이름에 '아파트'가 없음)


def _reb_rows(obj, name):
    rows, total = [], None
    for part in (obj.get(name) or []):
        rows += part.get("row") or []
        for h in part.get("head") or []:
            if isinstance(h, dict) and "list_total_count" in h:
                total = int(_num(h["list_total_count"]) or 0)
    return rows, total


def reb_index(key, errors, regions=()):
    """주간 아파트 매매가격지수 최근 26주: 전국·수도권·서울 + 관심 지역(시군구). 12시간마다."""
    try:
        cache = load_json(os.path.join(DATA_DIR, "reb-index.json"), {}) or {}
        if cache.get("at") and time.time() - cache["at"] < 12 * 3600 and cache.get("regions") == list(regions):
            return cache
        tid = cache.get("statbl_id") or REB_WEEKLY
        rows = []
        since = now_kst() - timedelta(days=26 * 7 + 6)
        for start in (since.strftime("%Y%m%d"), since.strftime("%Y%m"), None):
            rows = []
            for page in range(1, 13):
                url = REB + "SttsApiTblData.do?KEY=%s&Type=json&STATBL_ID=%s&DTACYCLE_CD=WK&pIndex=%d&pSize=1000" % (quote(key), tid, page)
                if start:
                    url += "&START_WRTTIME=" + start
                got, total = _reb_rows(json.loads(curl(url)), "SttsApiTblData")
                rows += got
                if not got or total is None or len(rows) >= total:
                    break
            if rows:
                break
        if not rows and tid == REB_WEEKLY:  # 표 번호가 바뀌었으면 목록에서 이름으로 다시 찾음
            lst, _ = _reb_rows(json.loads(curl(REB + "SttsApiTbl.do?KEY=%s&Type=json&pIndex=1&pSize=1000" % quote(key))), "SttsApiTbl")
            cand = [r for r in lst if (r.get("STATBL_NM") or "").replace(" ", "") in ("(주)매매가격지수", "(주)아파트매매가격지수")]
            if cand and cand[0].get("STATBL_ID") != tid:
                cache["statbl_id"] = cand[0]["STATBL_ID"]
                save_json(os.path.join(DATA_DIR, "reb-index.json"), dict(cache, at=0))
                return reb_index(key, errors, regions)
        if not rows:
            raise RuntimeError("주간 매매가격지수(%s) 자료가 비어 있어요" % tid)
        idx_rows = [r for r in rows if "지수" in (r.get("ITM_NM") or "")]
        rows = idx_rows or [r for r in rows if "변동" not in (r.get("ITM_NM") or "")] or rows  # ITM_ID를 안 주면 지수·변동률이 섞여 옴
        series = {}
        for r in rows:
            full = (r.get("CLS_FULLNM") or r.get("CLS_NM") or "").strip()
            v = _num(r.get("DTA_VAL"))
            t = str(r.get("WRTTIME_IDTFR_ID") or r.get("WRTTIME_DESC") or "")
            if full and v is not None and t:
                series.setdefault(full, {})[t] = v
        def last(nm):
            return nm.replace(">", " ").split()[-1] if nm else ""
        keep = []
        for want in ("전국", "수도권", "서울"):
            hit = [n for n in series if last(n) == want or n == want]
            if hit:
                keep.append((want, min(hit, key=len)))
        for code in regions:  # 관심 지역: 시도 이름이 들어 있고 끝이 그 시군구인 것
            nm = region_name(code).split()
            sido, sgg = nm[0], nm[-1]
            hit = [n for n in series if last(n) == sgg and (sido[:2] in n or len(nm) == 1)]
            if hit:
                keep.append((region_name(code), min(hit, key=len)))
        out = {"at": time.time(), "statbl_id": tid, "regions": list(regions), "src": "한국부동산원 R-ONE",
               "series": dict((label, sorted(series[n].items())[-26:]) for label, n in keep)}
        if not out["series"]:
            raise RuntimeError("전국·서울 지수를 찾지 못했어요 (지역 이름 예: %s)" % ", ".join(list(series)[:5]))
        save_json(os.path.join(DATA_DIR, "reb-index.json"), out)
        return out
    except Exception as e:  # noqa: BLE001
        errors.append("부동산원 지수: %s" % str(e)[:140])
        return None


# ---------------------------------------------------------------- 화면용 묶기
def _type(area):
    return int(round(area))


def build_view(c, w, errors, reb=None):
    today = now_kst().strftime("%Y-%m-%d")
    since = (now_kst() - timedelta(days=400)).strftime("%Y-%m-%d")
    regions = []
    for lawd in w["regions"]:
        rows = c.execute("SELECT ymd, price, area FROM re_trade WHERE lawd=? AND ymd>=? AND cancel=''", (lawd, since)).fetchall()
        bym = {}
        for ymd, price, area in rows:
            bym.setdefault(ymd[:7], []).append(price / area)
        trend = []
        for m in sorted(bym)[-13:]:
            v = sorted(bym[m])
            trend.append([m, len(v), round(v[len(v) // 2] * PY, 1)])  # 월, 거래 수, 평당 중위가(만원)
        regions.append({"lawd": lawd, "name": region_name(lawd), "trend": trend, "count": len(rows),
                        "fetched": float(meta(c, "init:" + lawd, 0) or 0) > 0})
    # 관심단지의 실거래: 오늘(최근 3일) 새로 올라온 것 + 최근 계약 순 (관심 지역 전체가 아니라 관심단지만)
    def mine(r):
        return any(cx["lawd"] == r[0] and ((cx.get("seq") and cx["seq"] == r[1]) or (not cx.get("seq") and cx["name"] == r[2])) for cx in w["complexes"])
    lw = tuple(sorted(set(cx["lawd"] for cx in w["complexes"]))) or ("-",)
    q = ",".join("?" * len(lw))
    cols = "lawd, seq, apt, umd, area, floor, price, ymd, dong, built, cancel, how, seen"
    new = [r for r in c.execute("SELECT %s FROM re_trade WHERE lawd IN (%s) AND seen>=? ORDER BY seen DESC, ymd DESC LIMIT 2000" % (cols, q),
                                lw + ((now_kst() - timedelta(days=3)).isoformat(),)).fetchall() if mine(r)][:60]
    recent = [r for r in c.execute("SELECT %s FROM re_trade WHERE lawd IN (%s) ORDER BY ymd DESC, seen DESC LIMIT 4000" % (cols, q), lw).fetchall()
              if mine(r)][:60]

    def deal(r):
        lawd, seq, apt, umd, area, floor, price, ymd, dong, built, cancel, how, seen = r
        prev = c.execute("SELECT price, ymd FROM re_trade WHERE lawd=? AND apt=? AND ABS(area-?)<1 AND ymd<? AND cancel='' ORDER BY ymd DESC LIMIT 1",
                         (lawd, apt, area, ymd)).fetchone()
        top = c.execute("SELECT MAX(price) FROM re_trade WHERE lawd=? AND apt=? AND ABS(area-?)<1 AND ymd<? AND cancel=''", (lawd, apt, area, ymd)).fetchone()[0]
        return {"lawd": lawd, "region": region_name(lawd), "seq": seq, "apt": apt, "umd": umd, "area": area, "floor": floor, "price": price,
                "ymd": ymd, "dong": dong, "built": built, "cancel": bool(cancel), "how": how, "new": bool(seen) and seen[:10] == today,
                "prev": prev[0] if prev else None, "prev_ymd": prev[1] if prev else None, "high": bool(top) and price > top and not cancel}
    complexes = []
    for cx in w["complexes"]:
        cond, args = ("seq=?", (cx["seq"],)) if cx.get("seq") else ("apt=?", (cx["name"],))
        tr = c.execute("SELECT area, floor, price, ymd, dong, cancel, built, umd FROM re_trade WHERE lawd=? AND %s ORDER BY ymd" % cond,
                       (cx["lawd"],) + args).fetchall()
        rn = c.execute("SELECT area, floor, deposit, monthly, ymd, kind FROM re_rent WHERE lawd=? AND apt=? ORDER BY ymd", (cx["lawd"], cx["name"])).fetchall()
        types = {}
        for area, floor, price, ymd, dong, cancel, built, umd in tr:
            t = types.setdefault(_type(area), {"area": area, "deals": [], "rents": []})
            t["deals"].append([ymd, price, floor, dong, bool(cancel)])
        for area, floor, dep, mon, ymd, kind in rn:
            t = types.setdefault(_type(area), {"area": area, "deals": [], "rents": []})
            t["rents"].append([ymd, dep, mon, floor])
        tl = []
        for tk in sorted(types):
            t = types[tk]
            ok = [d for d in t["deals"] if not d[4]]
            last = ok[-1] if ok else None
            hi = max(ok, key=lambda d: d[1]) if ok else None
            jeonse = [r for r in t["rents"] if not r[2]]
            lj = jeonse[-1] if jeonse else None
            yr = [d for d in ok if d[0] >= (now_kst() - timedelta(days=365)).strftime("%Y-%m-%d")]
            # 가격 비교용: 월별 중위 거래가 (해제 뺌, 최근 N개월)
            mcut = (now_kst() - timedelta(days=31 * common.settings().get("realestate_months", 13))).strftime("%Y-%m")
            bym = {}
            for d in ok:
                if d[0][:7] >= mcut:
                    bym.setdefault(d[0][:7], []).append(d[1])
            monthly = [[m, sorted(v)[len(v) // 2], len(v)] for m, v in sorted(bym.items())]
            tl.append({"type": tk, "area": round(t["area"], 2), "py": round(t["area"] / PY, 1), "last": last, "high": hi, "monthly": monthly,
                       "n_year": len(yr), "jeonse": lj, "ratio": round(lj[1] / last[1] * 100) if lj and last else None,
                       "deals": t["deals"][-40:], "rents": t["rents"][-20:]})
        info = tr[-1] if tr else None
        complexes.append({"lawd": cx["lawd"], "region": region_name(cx["lawd"]), "seq": cx.get("seq") or "", "name": cx["name"],
                          "umd": (info[7] if info else cx.get("umd") or ""), "built": (info[6] if info else None), "types": tl,
                          "n": len(tr)})
    # 지역마다 거래된 단지 목록(관심단지 추가용)
    apts = {}
    for lawd in w["regions"]:
        apts[lawd] = [{"seq": r[0], "name": r[1], "umd": r[2], "n": r[3], "built": r[4]} for r in c.execute(
            "SELECT seq, apt, umd, COUNT(*), MAX(built) FROM re_trade WHERE lawd=? AND ymd>=? GROUP BY seq, apt ORDER BY COUNT(*) DESC LIMIT 400",
            (lawd, since)).fetchall()]
    return {"updated_at": now_kst().isoformat(timespec="seconds"), "regions": regions, "new": [deal(r) for r in new],
            "recent": [deal(r) for r in recent], "complexes": complexes, "apts": apts, "reb": reb, "errors": errors,
            "key": bool(keys().get("DATA_GO_KR_KEY")), "reb_key": bool(keys().get("REB_KEY")),
            "watch": w, "period_sec": common.settings().get("realestate_sec", 21600)}


def write_js(view):
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.REALESTATE = %s;\n" % json.dumps(view, ensure_ascii=False, separators=(",", ":")))
    os.replace(tmp, OUT_JS)


def refresh(force=False):
    """주기가 지났거나 force면 관심 지역을 새로 받고, 화면용 자료를 만든다"""
    w = load_watch()
    k = keys()
    c = connect()
    errors = []
    fetched = False
    period = common.settings().get("realestate_sec", 21600)
    try:
        # 평소엔 DB(market.db)에 쌓아 둔 것만 읽어 화면을 만든다. 국토부에 묻는 건 주기(기본 6시간)가 지났거나,
        # 새로 넣은 지역이 있거나, '다시 받기'를 눌렀을 때뿐 — 그때도 이번 달·지난달만(지난 달들은 7일마다).
        due = force or time.time() - float(meta(c, "refreshed_at", 0) or 0) >= period
        pending = [r for r in w["regions"] if meta(c, "init:" + r) is None]
        if k.get("DATA_GO_KR_KEY") and (due or pending):
            months = common.settings().get("realestate_months", 13)
            new = init = 0
            for lawd in (w["regions"] if due else pending):
                a, b = refresh_region(c, lawd, k["DATA_GO_KR_KEY"], months, errors)
                new, init = new + a, init + b
            if due:
                set_meta(c, "refreshed_at", time.time())
            c.commit()
            fetched = True
            log("국토부 수신 %d개 지역%s · 새로 신고된 거래 %d건%s%s" % (
                len(w["regions"]) if due else len(pending), "" if due else "(새 지역)", new,
                " · 새 지역 처음 쌓은 거래 %d건" % init if init else "", (" · 오류 " + "; ".join(errors[:3])) if errors else ""))
        elif not k.get("DATA_GO_KR_KEY"):
            errors.append("공공데이터포털 키가 없어요 (keys.env의 DATA_GO_KR_KEY)")
        reb = reb_index(k["REB_KEY"], errors, w["regions"]) if k.get("REB_KEY") else None
        view = build_view(c, w, errors, reb)
        view["refreshed_at"] = float(meta(c, "refreshed_at", 0) or 0)
        view["next_at"] = view["refreshed_at"] + period if view["refreshed_at"] else None
        view["fetched"] = fetched
        lw = tuple(w["regions"]) or ("-",)
        view["db_count"] = c.execute("SELECT COUNT(*) FROM re_trade WHERE lawd IN (%s)" % ",".join("?" * len(lw)), lw).fetchone()[0]
    finally:
        c.close()
    write_js(view)
    return view


def handle(req):
    """market.py --json 다리에서 부름: {op: "re", sub: view|refresh|region-add|region-remove|complex-add|complex-remove}"""
    sub = req.get("sub") or "view"
    w = load_watch()
    if sub == "region-add":
        code = str(req.get("lawd") or "")
        if not re.match(r"^\d{5}$", code) or code not in [s[0] for s in sigungu()]:
            return {"ok": False, "error": "시군구를 골라 주세요"}
        if code not in w["regions"]:
            w["regions"].append(code)
            save_watch(w)
    elif sub == "region-remove":
        code = str(req.get("lawd") or "")
        w["regions"] = [r for r in w["regions"] if r != code]
        w["complexes"] = [x for x in w["complexes"] if x["lawd"] != code]
        save_watch(w)
    elif sub == "complex-add":
        cx = {"lawd": str(req.get("lawd") or ""), "seq": str(req.get("seq") or ""), "name": str(req.get("name") or "").strip()}
        if not cx["name"] or cx["lawd"] not in w["regions"]:
            return {"ok": False, "error": "단지를 골라 주세요"}
        if not any(x["lawd"] == cx["lawd"] and (x.get("seq") or x["name"]) == (cx["seq"] or cx["name"]) for x in w["complexes"]):
            w["complexes"].append(cx)
            save_watch(w)
    elif sub == "complex-remove":
        key = str(req.get("seq") or req.get("name") or "")
        w["complexes"] = [x for x in w["complexes"] if not (x["lawd"] == str(req.get("lawd")) and (x.get("seq") or x["name"]) == key)]
        save_watch(w)
    view = refresh(force=(sub == "refresh"))
    if req.get("with_sigungu"):
        view["sigungu"] = sigungu()
    return {"ok": True, "data": view}


def check():
    k = keys()
    print("키 파일:", KEYS_ENV, "있음" if os.path.exists(KEYS_ENV) else "없음")
    print("DATA_GO_KR_KEY:", "있음 (%s…)" % k["DATA_GO_KR_KEY"][:4] if k.get("DATA_GO_KR_KEY") else "없음")
    print("REB_KEY:", "있음" if k.get("REB_KEY") else "없음 (부동산원 지수는 건너뜀)")
    if k.get("DATA_GO_KR_KEY"):
        ym = months_back(1)[0]
        for nm, url in (("매매", TRADE), ("전월세", RENT)):
            try:
                print("%s 강남구 %s: %d건" % (nm, ym, len(molit(url, "11680", ym, k["DATA_GO_KR_KEY"]))))
            except Exception as e:  # noqa: BLE001
                print("%s 실패: %s" % (nm, e))
    if k.get("REB_KEY"):
        errs = []
        r = reb_index(k["REB_KEY"], errs, load_watch()["regions"])
        print("부동산원 지수:", "OK %s %s" % (r["statbl_id"], {k_: (v[-1] if v else None) for k_, v in r["series"].items()}) if r else errs)
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "check":
        return check()
    v = refresh(force="--force" in argv)
    print("지역 %d · 관심단지 %d · 새 거래 %d%s" % (len(v["regions"]), len(v["complexes"]), len(v["new"]),
                                            (" · 오류: " + "; ".join(v["errors"][:3])) if v["errors"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
