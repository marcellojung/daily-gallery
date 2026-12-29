"""한국투자증권 Open API(시세 조회 전용) — 투자 탭에서 씀. Python 3.9, 표준 라이브러리 + macOS curl.

키: kis.env(이 폴더) → 환경변수 → ../kis-autotrader/.env 순서로 KIS_APP_KEY / KIS_APP_SECRET을 찾는다.
주문·잔고 API는 부르지 않는다(조회만). 접근토큰은 data/kis-token.json에 저장해 하루 한 번만 발급한다.
API 사양: https://github.com/koreainvestment/open-trading-api (examples_llm)
"""
import io
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone

from common import DATA_DIR, KST, ROOT, load_json, now_kst

BASE = "https://openapi.koreainvestment.com:9443"
MASTER_URL = "https://new.real.download.dws.co.kr/common/master/frgn_code.mst.zip"
TOKEN_FILE = os.path.join(DATA_DIR, "kis-token.json")
EXCD_FILE = os.path.join(DATA_DIR, "kis-excd.json")
MINUTE_FILE = os.path.join(DATA_DIR, "kis-minutes.json")
H52_FILE = os.path.join(DATA_DIR, "kis-h52.json")
MASTER_FILE = os.path.join(DATA_DIR, "kis-frgn-master.json")
OVERRIDE_FILE = os.path.join(ROOT, "kis_codes.json")
CURL = "/usr/bin/curl" if os.path.exists("/usr/bin/curl") else "curl"
INTERVAL = 0.08  # 요청 사이 최소 간격(초). 실전 계정 초당 20건 제한보다 넉넉히

# 국내 업종지수 코드
KR_INDEX = {"^KS11": "0001", "^KQ11": "1001", "^KS200": "2001"}

# 해외지수·환율·금리·원자재: 한투 해외지수 마스터(frgn_code.mst)에 실제로 있는 코드 (2026-12 확인)
# [우리 심볼, 마스터 구분코드, 한투 코드]  — 틀리면 kis_codes.json에 {"심볼": ["구분", "코드"]}로 덮어쓰기
OVERSEAS_WANT = [
    ["^GSPC", "P", "SPX"], ["^IXIC", "P", "COMP"], ["^DJI", "P", ".DJI"], ["^SOX", "P", "SOX"], ["^VIX", "P", "VIX"],
    ["ES=F", "F", "EDNH"], ["NQ=F", "F", "ENXH"],
    ["^N225", "W", "JP#NI225"], ["000001.SS", "W", "SHANG"], ["^HSI", "W", "HK#HS"], ["^TWII", "W", "TW#WT"],
    ["^STOXX50E", "W", "SX5E"], ["^GDAXI", "W", "GR#DAX"], ["^FTSE", "W", "GB#FTSE"],
    # 환율 (원/유로·원/위안·달러인덱스는 아래 환율로 계산)
    ["KRW=X", "X", "FX@KRW"], ["JPYKRW=X", "X", "FX@KRWJS"], ["JPY=X", "X", "FX@JPY"], ["EURUSD=X", "X", "FX@EUR"],
    ["_GBP", "X", "FX@GBP"], ["_CAD", "X", "FX@CAD"], ["_SEK", "X", "FX@SEK"], ["_CHF", "X", "FX@CHF"], ["_CNY", "X", "FX@CNY"],
    # 금리 (美 2년·5년은 한투 목록에 없음)
    ["US1Y", "B", "Y0203"], ["^TNX", "B", "Y0202"], ["^TYX", "B", "Y0201"], ["US-FF", "B", "Y0204"], ["JP10Y", "B", "Y0207"],
    ["KR1Y", "R", "Y0104"], ["KR3Y", "R", "Y0101"], ["KR5Y", "R", "Y0105"], ["KR10Y", "R", "Y0106"], ["KR30Y", "R", "Y0117"],
    ["KRCORP3Y", "R", "Y0102"], ["KRCD91", "R", "Y0112"],
    # 원자재 (천연가스는 한투 목록에 없음)
    ["CL=F", "C", "WTIF"], ["BZ=F", "C", "BRENTF"], ["DUBAI", "C", "DUBAIF"], ["GC=F", "C", "NYGOLD"], ["SI=F", "C", "NYSILV"],
    ["LME-CU", "C", "LMECOC"], ["LME-AL", "C", "LMEALC"], ["LME-ZN", "C", "LMEZINC"], ["ZC=F", "C", "CHICORN"],
    ["KC=F", "C", "COFFE"], ["COTTON", "C", "COTTON"],
]
OVERSEAS_IDS = set(x[0] for x in OVERSEAS_WANT)
KR_RATE_NAMES = {"KR1Y": "국고채 1년", "KR3Y": "국고채 3년", "KR5Y": "국고채 5년", "KR10Y": "국고채 10년", "KR30Y": "국고채 30년",
                 "KRCORP3Y": "회사채 3년 AA-", "KRCD91": "CD 91일"}
# 계산해서 만드는 것 (한투 환율로)
DERIVED_IDS = {"EURKRW=X", "CNYKRW=X", "DX-Y.NYB"}
# 마스터 구분코드 → 기간별·분봉 API의 시장 분류 코드 후보 (앞에서부터 시도, 되는 것을 기억)
DIV_OF = {"W": ["N"], "P": ["N"], "M": ["N"], "F": ["N", "S"], "X": ["X"], "R": ["I"], "B": ["I"], "C": ["S", "N"]}
DIV_FILE = os.path.join(DATA_DIR, "kis-div.json")


class KisError(RuntimeError):
    pass


def _norm(s):
    return re.sub(r"[\s·\-_/().,&+]", "", str(s or "")).upper()


def _num(v):
    try:
        f = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _signed(v, sign):
    """한투 '전일 대비'는 부호 없이 오는 경우가 있어 부호코드(4·5=하락)로 맞춘다."""
    x = _num(v)
    if x is None:
        return None
    if str(sign) in ("4", "5"):
        return -abs(x)
    if str(sign) in ("1", "2"):
        return abs(x)
    return x


def _read_env(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def credentials():
    """(앱키, 앱시크릿, 어디서 찾았는지)"""
    for path, label in ((os.path.join(ROOT, "kis.env"), "kis.env"),):
        e = _read_env(path)
        if e.get("KIS_APP_KEY") and e.get("KIS_APP_SECRET"):
            return e["KIS_APP_KEY"], e["KIS_APP_SECRET"], label
    if os.environ.get("KIS_APP_KEY") and os.environ.get("KIS_APP_SECRET"):
        return os.environ["KIS_APP_KEY"], os.environ["KIS_APP_SECRET"], "환경변수"
    e = _read_env(os.path.join(os.path.dirname(ROOT), "kis-autotrader", ".env"))
    if e.get("KIS_APP_KEY") and e.get("KIS_APP_SECRET"):
        return e["KIS_APP_KEY"], e["KIS_APP_SECRET"], "kis-autotrader/.env"
    return "", "", ""


def _private_write(path, text):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


class Kis:
    def __init__(self, app_key, app_secret):
        self.key, self.secret = app_key, app_secret
        self.token = ""
        self.lock = threading.Lock()
        self.tlock = threading.Lock()
        self.next_at = 0.0
        self.calls = 0
        self.errors = []

    # ------------------------------------------------------------ HTTP (curl, 헤더는 파일로 넘겨 ps에 키가 보이지 않게)
    def _curl(self, method, url, headers, body=None, timeout=15):
        hf = tempfile.NamedTemporaryFile("w", delete=False, suffix=".h", encoding="utf-8")
        try:
            os.chmod(hf.name, 0o600)
            for k, v in headers.items():
                hf.write("%s: %s\n" % (k, v))
            hf.close()
            cmd = [CURL, "-sS", "-i", "--max-time", str(timeout), "-X", method, "-H", "@" + hf.name]
            if body is not None:
                cmd += ["--data-binary", "@-"]
            cmd.append(url)
            r = subprocess.run(cmd, input=(json.dumps(body).encode() if body is not None else None), capture_output=True)
        finally:
            try:
                os.unlink(hf.name)
            except OSError:
                pass
        if r.returncode != 0:
            raise KisError("curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:160]))
        raw = r.stdout.decode("utf-8", "ignore")
        head, body_text = raw, ""
        while True:
            parts = re.split(r"\r?\n\r?\n", head, maxsplit=1)
            if len(parts) < 2:
                break
            h, rest = parts
            if rest.startswith("HTTP/") and (" 100 " in h.split("\n")[0] or "Connection established" in h):
                head = rest
                continue
            head, body_text = h, rest
            break
        lines = head.splitlines()
        m = re.match(r"HTTP/\S+\s+(\d+)", lines[0] if lines else "")
        status = int(m.group(1)) if m else 0
        hdr = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdr[k.strip().lower()] = v.strip()
        try:
            data = json.loads(body_text) if body_text.strip() else {}
        except ValueError:
            data = {"_raw": body_text[:200]}
        return status, hdr, data

    def _throttle(self):
        with self.lock:
            now = time.time()
            if self.next_at > now:
                time.sleep(self.next_at - now)
            self.next_at = time.time() + INTERVAL

    # ------------------------------------------------------------ 접근토큰 (하루 한 번 발급, 파일에 저장)
    def access_token(self, force=False):
        with self.tlock:
            if self.token and not force:
                return self.token
            c = load_json(TOKEN_FILE, {}) or {}
            if not force and c.get("fp") == _fp(self.key) and c.get("exp", 0) - time.time() > 600:
                self.token = c["token"]
                return self.token
            self._throttle()
            st, _, d = self._curl("POST", BASE + "/oauth2/tokenP", {"content-type": "application/json; charset=utf-8"},
                                  {"grant_type": "client_credentials", "appkey": self.key, "appsecret": self.secret})
            if st != 200 or not d.get("access_token"):
                code = d.get("error_code") or d.get("msg_cd") or ""
                msg = d.get("error_description") or d.get("msg1") or d.get("_raw") or ""
                if code == "EGW00133":
                    msg = "접근토큰은 1분에 한 번만 발급돼요. 1분 뒤 다시 시도해요"
                raise KisError("한투 접근토큰 발급 실패 HTTP %s %s %s" % (st, code, msg))
            exp = time.time() + int(d.get("expires_in") or 86400)
            try:
                exp = datetime.strptime(d.get("access_token_token_expired", ""), "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST).timestamp()
            except (ValueError, TypeError):
                pass
            self.token = d["access_token"]
            _private_write(TOKEN_FILE, json.dumps({"fp": _fp(self.key), "token": self.token, "exp": exp}))
            return self.token

    def get(self, path, tr_id, params, tr_cont=""):
        """GET 조회. EGW00201(초당 건수 초과)은 잠깐 쉬고 다시, 토큰 만료는 한 번 새로 발급."""
        from urllib.parse import urlencode
        url = BASE + path + "?" + urlencode(params)
        renewed = False
        for attempt in range(4):
            self._throttle()
            headers = {"content-type": "application/json; charset=utf-8", "authorization": "Bearer " + self.access_token(),
                       "appkey": self.key, "appsecret": self.secret, "tr_id": tr_id, "custtype": "P", "tr_cont": tr_cont}
            st, hdr, d = self._curl("GET", url, headers)
            self.calls += 1
            code = str(d.get("msg_cd") or d.get("error_code") or "")
            msg = str(d.get("msg1") or d.get("error_description") or "")
            if st == 429 or code == "EGW00201" or "초당 거래건수" in msg:
                time.sleep(0.5 * (2 ** attempt))
                continue
            if code in ("EGW00123", "EGW00121") and not renewed:  # 토큰 만료·무효
                renewed = True
                self.access_token(force=True)
                continue
            if st != 200 or str(d.get("rt_cd", "0")) != "0":
                raise KisError("%s %s %s %s" % (tr_id, st, code, msg[:80]))
            return d, hdr.get("tr_cont", "")
        raise KisError("%s 요청 한도 초과" % tr_id)


def _fp(key):
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- 시간 도우미
def _et_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:  # noqa: BLE001
        return datetime.now(timezone(timedelta(hours=-5)))


def kr_state(now=None):
    n = now or now_kst()
    if n.weekday() >= 5:
        return "closed"
    hm = n.hour * 100 + n.minute
    if 900 <= hm < 1530:
        return "open"
    if 830 <= hm < 900:
        return "pre"
    if 1530 <= hm < 1800:
        return "post"
    return "closed"


def us_state():
    n = _et_now()
    if n.weekday() >= 5:
        return "closed"
    hm = n.hour * 100 + n.minute
    if 930 <= hm < 1600:
        return "open"
    if 400 <= hm < 930:
        return "pre"
    if 1600 <= hm < 2000:
        return "post"
    return "closed"


def _sec(hhmmss):
    s = str(hhmmss).zfill(6)
    return int(s[:2]) * 3600 + int(s[2:4]) * 60 + int(s[4:6])


def _frac(hhmmss, start="090000", end="153000"):
    a, b = _sec(start), _sec(end)
    return round(min(1.0, max(0.0, (_sec(hhmmss) - a) / float(b - a))), 4)


def _five_min(points):
    """[(hhmmss, 값)] → 5분 간격으로 줄인 [(hhmmss, 값)] (각 5분의 마지막 값)"""
    out = {}
    for t, v in sorted(points):
        s = _sec(t)
        out[s // 300] = (t, v)
    return [out[k] for k in sorted(out)]


def _epoch_kst(ymd, hhmmss):
    try:
        return int(datetime.strptime(str(ymd) + str(hhmmss).zfill(6), "%Y%m%d%H%M%S").replace(tzinfo=KST).timestamp())
    except ValueError:
        return None


def _q(sym, p, pc, **kw):
    ch = p - pc if p is not None and pc not in (None, 0) else None
    q = {"s": sym, "p": p, "pc": pc, "ch": ch, "chp": (ch / pc * 100 if ch is not None else None), "src": "kis",
         "hi": None, "lo": None, "h52": None, "l52": None, "vol": None, "t": int(time.time()), "st": "closed",
         "rs": None, "re": None, "sp": [], "sx": None, "yn": "", "cur": "", "ex": "한투", "type": "", "tz": ""}
    q.update({k: v for k, v in kw.items() if v is not None})
    for k in ("p", "pc", "ch", "hi", "lo", "h52", "l52"):
        if isinstance(q.get(k), float):
            q[k] = round(q[k], 4)
    if q.get("chp") is not None:
        q["chp"] = round(q["chp"], 3)
    return q


# ---------------------------------------------------------------- 국내
def kr_indices(k, syms):
    """코스피·코스닥·코스피200: 현재지수 + 5분 일중 지수 + 시장 전체 상승·하락 종목 수"""
    quotes, breadth, errors = {}, {}, {}
    st = kr_state()
    for sym in syms:
        code = KR_INDEX.get(sym)
        if not code:
            continue
        try:
            d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-index-price", "FHPUP02100000",
                         {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code})
            o = d.get("output") or {}
            if isinstance(o, list):
                o = o[0] if o else {}
            p = _num(o.get("bstp_nmix_prpr"))
            ch = _signed(o.get("bstp_nmix_prdy_vrss"), o.get("prdy_vrss_sign"))
            if p is None:
                raise KisError("지수 값 없음")
            pc = p - ch if ch is not None else None
            # 5분 일중 지수 (연속 조회 최대 4쪽)
            pts, cont = [], ""
            for _ in range(4):
                dd, nxt = k.get("/uapi/domestic-stock/v1/quotations/inquire-index-timeprice", "FHPUP02110200",
                                {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code, "FID_INPUT_HOUR_1": "300"}, tr_cont=cont)
                rows = dd.get("output") or []
                if isinstance(rows, dict):
                    rows = [rows]
                for r in rows:
                    t, v = str(r.get("bsop_hour") or "").zfill(6), _num(r.get("bstp_nmix_prpr"))
                    if v is not None and "090000" <= t <= "153500":
                        pts.append((t, v))
                if nxt not in ("M", "F") or not rows:
                    break
                cont = "N"
            pts = sorted(set(pts))
            quotes[sym] = _q(sym, p, pc, hi=_num(o.get("bstp_nmix_hgpr")), lo=_num(o.get("bstp_nmix_lwpr")),
                             vol=_num(o.get("acml_vol")), st=st, cur="KRW", sp=[v for _, v in pts], sx=[_frac(t) for t, _ in pts] or None,
                             rs=_epoch_kst(now_kst().strftime("%Y%m%d"), "090000"), re=_epoch_kst(now_kst().strftime("%Y%m%d"), "153000"))
            breadth[sym] = {"up": int(_num(o.get("ascn_issu_cnt")) or 0), "flat": int(_num(o.get("stnr_issu_cnt")) or 0),
                            "down": int(_num(o.get("down_issu_cnt")) or 0), "uplim": int(_num(o.get("uplm_issu_cnt")) or 0),
                            "dnlim": int(_num(o.get("lslm_issu_cnt")) or 0)}
        except Exception as e:  # noqa: BLE001
            errors[sym] = str(e)[:140]
    return quotes, breadth, errors


def kr_stocks(k, syms):
    """국내 종목 현재가: 관심종목(멀티종목) 시세조회로 30개씩"""
    quotes, errors, names = {}, {}, {}
    codes = [(s, s.split(".")[0]) for s in syms if re.match(r"^\d{6}\.(KS|KQ)$", s)]
    st = kr_state()
    for i in range(0, len(codes), 30):
        chunk = codes[i:i + 30]
        params = {}
        for j, (_, c) in enumerate(chunk, 1):
            params["FID_COND_MRKT_DIV_CODE_%d" % j] = "J"
            params["FID_INPUT_ISCD_%d" % j] = c
        try:
            d, _ = k.get("/uapi/domestic-stock/v1/quotations/intstock-multprice", "FHKST11300006", params)
        except Exception as e:  # noqa: BLE001
            for s, _ in chunk:
                errors[s] = str(e)[:140]
            continue
        rows = d.get("output") or []
        if isinstance(rows, dict):
            rows = [rows]
        by = {str(r.get("inter_shrn_iscd", "")).strip(): r for r in rows}
        for s, c in chunk:
            r = by.get(c)
            p = _num(r.get("inter2_prpr")) if r else None
            if not r or p is None or p == 0:
                errors[s] = "시세 없음"
                continue
            pc = _num(r.get("inter2_prdy_clpr"))
            if not pc:
                ch = _signed(r.get("inter2_prdy_vrss"), r.get("prdy_vrss_sign"))
                pc = p - ch if ch is not None else None
            names[s] = str(r.get("inter_kor_isnm") or "").strip()
            quotes[s] = _q(s, p, pc, hi=_num(r.get("inter2_hgpr")), lo=_num(r.get("inter2_lwpr")), vol=_num(r.get("acml_vol")),
                           st=st, cur="KRW", yn=names[s], ex=str(r.get("kospi_kosdaq_cls_name") or "KRX").strip() or "KRX",
                           rs=_epoch_kst(now_kst().strftime("%Y%m%d"), "090000"), re=_epoch_kst(now_kst().strftime("%Y%m%d"), "153000"))
    return quotes, errors, names


def kr_detail(k, sym, q):
    """관심종목: 250일(≈52주) 최고·최저 + 1분봉으로 만든 일중 선(파일에 모아 두고 새 분만 받음)"""
    code = sym.split(".")[0]
    try:
        d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100",
                     {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
        o = d.get("output") or {}
        q["h52"], q["l52"] = _num(o.get("d250_hgpr")), _num(o.get("d250_lwpr"))
    except Exception:  # noqa: BLE001
        pass
    q["sp"], q["sx"] = minute_series(k, code)


def kr_h52(k, syms, quotes):
    """관심종목이 아닌 국내 종목의 250일(≈52주) 최고·최저. 하루에 한 번만 받아 파일에 둔다."""
    day = now_kst().strftime("%Y%m%d")
    cache = load_json(H52_FILE, {}) or {}
    if cache.get("day") != day:
        cache = {"day": day, "v": {}}
    changed = False
    for s in syms:
        q = quotes.get(s)
        if not q or q.get("h52"):
            continue
        v = cache["v"].get(s)
        if not v:
            try:
                d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100",
                             {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": s.split(".")[0]})
            except Exception:  # noqa: BLE001
                continue
            o = d.get("output") or {}
            v = [_num(o.get("d250_hgpr")), _num(o.get("d250_lwpr"))]
            if not v[0]:
                continue
            cache["v"][s], changed = v, True
        q["h52"] = max(v[0], q.get("hi") or 0)
        q["l52"] = min(v[1], q.get("lo") or v[1]) if v[1] else None
    if changed:
        _private_write(H52_FILE, json.dumps(cache, separators=(",", ":")))


_minute_lock = threading.Lock()


def minute_series(k, code):
    with _minute_lock:
        cache = load_json(MINUTE_FILE, {}) or {}
    ent = cache.get(code) or {}
    bars = dict(ent.get("bars") or {})
    bday = ent.get("day") or ""
    # 최근 쪽부터 30분씩 거꾸로, 이미 있는 시각에 닿으면 멈춤 (처음엔 최대 14쪽 = 하루치)
    cursor = min(now_kst().strftime("%H%M%S"), "153000") if kr_state() in ("open", "pre") else "153000"
    got_day = ""
    for _ in range(14):
        try:
            d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice", "FHKST03010200",
                         {"FID_ETC_CLS_CODE": "", "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code,
                          "FID_INPUT_HOUR_1": cursor, "FID_PW_DATA_INCU_YN": "Y"})
        except Exception:  # noqa: BLE001
            break
        rows = d.get("output2") or []
        if not rows:
            break
        last_day = max(str(r.get("stck_bsop_date") or "") for r in rows)
        if not got_day:
            got_day = last_day
            if got_day != bday:
                bars, bday = {}, got_day
        oldest, hit = "235959", False
        for r in rows:
            if str(r.get("stck_bsop_date") or "") != got_day:
                continue
            t, v = str(r.get("stck_cntg_hour") or "").zfill(6), _num(r.get("stck_prpr"))
            if v is None:
                continue
            if t in bars:
                hit = True
            bars[t] = v
            oldest = min(oldest, t)
        if hit or oldest <= "090000" or oldest == "235959":
            break
        cursor = (datetime.strptime(oldest, "%H%M%S") - timedelta(minutes=1)).strftime("%H%M%S")
    with _minute_lock:
        cache = load_json(MINUTE_FILE, {}) or {}
        cache[code] = {"day": bday, "bars": bars}
        _private_write(MINUTE_FILE, json.dumps(cache, separators=(",", ":")))
    pts = _five_min([(t, v) for t, v in bars.items() if "090000" <= t <= "153000"])
    return [v for _, v in pts], ([_frac(t) for t, _ in pts] or None)


# ---------------------------------------------------------------- 미국 주식·ETF
EXCHANGES = ["NAS", "NYS", "AMS"]


def _us_symbol_variants(sym):
    s = sym.upper()
    v = [s]
    if "-" in s:
        a, b = s.split("-", 1)
        v += [a + b.lower(), s.replace("-", "/"), s.replace("-", "."), s.replace("-", "")]
    return v


def us_stocks(k, syms, detail_syms=()):
    """미국 주식·ETF: 현재가상세(52주·고저 포함), 관심종목은 5분봉 일중 선까지"""
    quotes, errors = {}, {}
    ex_cache = load_json(EXCD_FILE, {}) or {}
    st = us_state()
    changed = False
    for sym in syms:
        neg = ex_cache.get("_miss2", {}).get(sym)
        if neg and time.time() - neg < 86400:  # 하루 안에 못 찾았던 종목은 건너뛰고 Yahoo로
            errors[sym] = "한투에서 찾지 못함(하루 동안 건너뜀)"
            continue
        tries = []
        if sym in ex_cache:
            tries.append(tuple(ex_cache[sym]))
        for v in _us_symbol_variants(sym):
            for e in EXCHANGES:
                if (e, v) not in tries:
                    tries.append((e, v))
        o, used = None, None
        last_err = ""
        for e, v in tries[:16]:
            try:
                d, _ = k.get("/uapi/overseas-price/v1/quotations/price-detail", "HHDFS76200200", {"AUTH": "", "EXCD": e, "SYMB": v})
            except Exception as err:  # noqa: BLE001
                last_err = str(err)[:120]
                continue
            out = d.get("output") or {}
            if _num(out.get("last")):
                o, used = out, (e, v)
                break
        if not o:
            errors[sym] = last_err or "거래소에서 찾지 못함"
            if not last_err:
                ex_cache.setdefault("_miss2", {})[sym] = time.time()
                changed = True
            continue
        if ex_cache.get(sym) != list(used):
            ex_cache[sym] = list(used)
            changed = True
        p, pc = _num(o.get("last")), _num(o.get("base"))
        q = _q(sym, p, pc, hi=_num(o.get("high")), lo=_num(o.get("low")), h52=_num(o.get("h52p")), l52=_num(o.get("l52p")),
               vol=_num(o.get("tvol")), cur=o.get("curr") or "USD", ex={"NAS": "NASDAQ", "NYS": "NYSE", "AMS": "AMEX"}.get(used[0], used[0]), st=st)
        if sym in detail_syms:
            try:
                q["sp"], q["sx"], q["rs"], q["re"] = us_minutes(k, used[0], used[1])
            except Exception:  # noqa: BLE001
                pass
        quotes[sym] = q
    if changed:
        from common import save_json
        save_json(EXCD_FILE, ex_cache)
    return quotes, errors


def us_minutes(k, excd, symb):
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-itemchartprice", "HHDFS76950200",
                 {"AUTH": "", "EXCD": excd, "SYMB": symb, "NMIN": "5", "PINC": "1", "NEXT": "", "NREC": "120", "FILL": "", "KEYB": ""})
    o1 = d.get("output1") or {}
    rows = d.get("output2") or []
    if not rows:
        return [], None, None, None
    day = max(str(r.get("xymd") or "") for r in rows)
    pts = sorted((str(r.get("xhms") or "").zfill(6), _num(r.get("last"))) for r in rows if str(r.get("xymd") or "") == day)
    pts = [(t, v) for t, v in pts if v is not None]
    start, end = str(o1.get("stim") or "093000").zfill(6), str(o1.get("etim") or "160000").zfill(6)
    if not ("000000" < start < end):
        start, end = "093000", "160000"
    rs = re_ = None
    try:
        ks, ke = str(o1.get("sktm") or ""), str(o1.get("ektm") or "")
        kd = max(str(r.get("kymd") or "") for r in rows)
        if ks and ke and kd:
            rs = _epoch_kst(kd, ks)
            re_ = _epoch_kst(kd, ke)
            if re_ and rs and re_ < rs:
                re_ += 86400
    except ValueError:
        pass
    return [v for _, v in pts], [_frac(t, start, end) for t, _ in pts] or None, rs, re_


# ---------------------------------------------------------------- 해외지수·환율·금리·원자재 (마스터 코드)
def load_master(force=False):
    m = load_json(MASTER_FILE, None)
    if m and not force and time.time() - m.get("_at", 0) < 7 * 86400:
        return m["rows"]
    r = subprocess.run([CURL, "-sSL", "--max-time", "30", MASTER_URL], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        if m:
            return m["rows"]
        raise KisError("해외지수 마스터 파일을 받지 못했어요 (curl %s)" % r.returncode)
    rows = []
    with zipfile.ZipFile(io.BytesIO(r.stdout)) as z:
        name = [n for n in z.namelist() if n.lower().endswith(".mst")][0]
        text = z.read(name).decode("cp949", "ignore")
    for row in text.splitlines():
        if not row.strip():
            continue
        cls = row[0:1]
        body = row[:-14] if len(row) > 14 else row
        symb = body[1:11].strip()
        if cls == "X":
            eng, kor = body[11:40].strip(), body[40:80].strip()
        else:
            eng, kor = body[11:50].strip(), row[50:75].strip()
        rows.append([cls, symb, eng, kor])
    from common import save_json
    save_json(MASTER_FILE, {"_at": time.time(), "rows": rows})
    return rows


def resolve_codes(rows):
    """우리 심볼 → [구분코드, 한투 코드, 한글명]. 마스터에 있는 것만. kis_codes.json(직접 지정)이 먼저."""
    over = load_json(OVERRIDE_FILE, {}) or {}
    have = {(r[0], r[1]): (r[3] or r[2]) for r in rows}
    out = {}
    for sym, cls, code in OVERSEAS_WANT:
        if sym in over and isinstance(over[sym], list) and len(over[sym]) >= 2:
            out[sym] = [over[sym][0], over[sym][1], have.get((over[sym][0], over[sym][1]), "")]
        elif (cls, code) in have:
            out[sym] = [cls, code, have[(cls, code)]]
    return out


def overseas(k, codes, syms):
    """해외지수·환율: 분봉 API(현재가+일중 선), 금리·원자재: 기간별시세 API(현재가+20일 선)"""
    quotes, errors = {}, {}
    today = now_kst()
    for sym in syms:
        c = codes.get(sym)
        if not c:
            continue
        cls, code, kname = c
        known = (load_json(DIV_FILE, {}) or {}).get(code)  # 종목마다 되는 분류 코드를 기억
        divs = ([known] if known else []) + [d for d in DIV_OF.get(cls, ["N"]) if d != known]
        last = None
        for div in divs:
            try:
                quotes[sym] = _overseas_one(k, sym, cls, code, kname, div, today)
                if div != known:
                    from common import save_json
                    dv = load_json(DIV_FILE, {}) or {}
                    dv[code] = div
                    save_json(DIV_FILE, dv)
                last = None
                break
            except Exception as e:  # noqa: BLE001
                last = e
        if last is not None:
            errors[sym] = "%s(%s): %s" % (code, cls, str(last)[:110])
    return quotes, errors


MINUTES = {"NQ=F": []}  # 시세와 함께 오는 1분봉을 남겨 둘 종목 (market.refresh가 intraday.keep으로 모은다)


def _overseas_one(k, sym, cls, code, kname, div, today):
    """해외지수·환율은 분봉 API(현재가+일중 선), 금리·원자재는 기간별시세 API(현재가+20일 선)"""
    if div in ("N", "X"):
        d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-indexchartprice", "FHKST03030200",
                     {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_HOUR_CLS_CODE": "0", "FID_PW_DATA_INCU_YN": "N"})
        o = d.get("output1") or {}
        rows = d.get("output2") or []
        if sym in MINUTES:
            MINUTES[sym] = rows
        day = max([str(r.get("stck_bsop_date") or "") for r in rows] or [""])
        pts = sorted((str(r.get("stck_cntg_hour") or "").zfill(6), _num(r.get("optn_prpr") or r.get("ovrs_nmix_prpr")))
                     for r in rows if str(r.get("stck_bsop_date") or "") == day)
        pts = _five_min([(t, v) for t, v in pts if v is not None])
        kind = "i"
        if len(pts) < 2:  # 환율은 일중 분봉이 비어서 오는 경우가 있어 20일 일별 선으로 (1시간 저장)
            pts, kind = _daily_spark(k, code, div, today), "d"
    else:
        d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "FHKST03030100",
                     {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_PERIOD_DIV_CODE": "D",
                      "FID_INPUT_DATE_1": (today - timedelta(days=35)).strftime("%Y%m%d"), "FID_INPUT_DATE_2": today.strftime("%Y%m%d")})
        o = d.get("output1") or {}
        rows = d.get("output2") or []
        pts = sorted((str(r.get("stck_bsop_date") or ""), _num(r.get("ovrs_nmix_prpr"))) for r in rows)
        pts = [(t, v) for t, v in pts if v is not None][-20:]
        kind = "d"
    p = _num(o.get("ovrs_nmix_prpr"))
    pc = _num(o.get("ovrs_nmix_prdy_clpr"))
    if pc is None and p is not None:
        ch = _signed(o.get("ovrs_nmix_prdy_vrss"), o.get("prdy_vrss_sign"))
        pc = p - ch if ch is not None else None
    if p is None or p == 0:  # 분류 코드가 안 맞으면 오류 없이 0과 빈 목록이 온다 → 다른 분류 코드로 다시
        raise KisError("값 없음(0)" if p == 0 else "값 없음")
    st = "closed"
    if div == "X" and today.weekday() < 5:
        st = "open"
    elif sym in ("^GSPC", "^IXIC", "^DJI", "^SOX", "^VIX"):
        st = us_state()
    elif cls == "F" and today.weekday() < 5 and not (today.weekday() == 0 and today.hour < 8):
        st = "open"
    return _q(sym, p, pc, hi=_num(o.get("ovrs_prod_hgpr")), lo=_num(o.get("ovrs_prod_lwpr")),
              vol=_num(o.get("acml_vol")), yn=kname, sp=[v for _, v in pts], sk=kind, st=st)


SPARK_FILE = os.path.join(DATA_DIR, "kis-daily-spark.json")


def _daily_spark(k, code, div, today):
    cache = load_json(SPARK_FILE, {}) or {}
    c = cache.get(code)
    if c and time.time() - c.get("at", 0) < 3600:
        return [tuple(x) for x in c.get("pts", [])]
    try:
        d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "FHKST03030100",
                     {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_PERIOD_DIV_CODE": "D",
                      "FID_INPUT_DATE_1": (today - timedelta(days=35)).strftime("%Y%m%d"), "FID_INPUT_DATE_2": today.strftime("%Y%m%d")})
        rows = d.get("output2") or []
        pts = sorted((str(r.get("stck_bsop_date") or ""), _num(r.get("ovrs_nmix_prpr"))) for r in rows)
        pts = [(t, v) for t, v in pts if v is not None][-20:]
    except Exception:  # noqa: BLE001
        pts = []
    cache[code] = {"at": time.time(), "pts": pts}
    from common import save_json
    save_json(SPARK_FILE, cache)
    return pts


def kr_rates_from(quotes):
    items = []
    for sym in KR_RATE_NAMES:
        q = quotes.get(sym)
        if not q or q.get("p") is None:
            continue
        items.append({"n": KR_RATE_NAMES[sym], "v": q["p"], "pv": q.get("pc"),
                      "bp": round((q["p"] - q["pc"]) * 100, 1) if q.get("pc") is not None else None,
                      "d": now_kst().strftime("%Y-%m-%d"), "sp": q.get("sp") or []})
    return items


def dollar_index(e, j, gb, ca, se, ch):
    """달러인덱스 ICE 공식: 유로·엔·파운드·캐나다달러·크로나·프랑"""
    return 50.14348112 * e ** -0.576 * j ** 0.136 * gb ** -0.119 * ca ** 0.091 * se ** 0.042 * ch ** 0.036


def derive_fx(quotes):
    """한투 환율로 원/유로 · 원/위안 · 달러인덱스(ICE 공식)를 계산한다. 원/엔은 1엔 기준으로 맞춘다."""
    out = {}
    g = lambda s: quotes.get(s) if quotes.get(s) and quotes[s].get("p") else None  # noqa: E731
    jk = g("JPYKRW=X")
    if jk and jk["p"] > 100:  # 100엔 기준으로 왔으면 1엔 기준으로 (화면에서 ×100)
        for f in ("p", "pc", "ch", "hi", "lo"):
            if jk.get(f) is not None:
                jk[f] = round(jk[f] / 100.0, 6)
        jk["sp"] = [round(v / 100.0, 6) for v in jk.get("sp") or []]

    def make(sym, name, fn, parts):
        if not all(parts):
            return
        try:
            p = fn(*[x["p"] for x in parts])
            pc = fn(*[x["pc"] for x in parts]) if all(x.get("pc") for x in parts) else None
        except (TypeError, ValueError, ZeroDivisionError):
            return
        q = _q(sym, p, pc, yn=name + " (한투 환율로 계산)", st=parts[0].get("st") or "closed", cur="", sk=parts[0].get("sk"))
        sps = [x.get("sp") or [] for x in parts]
        n = min(len(v) for v in sps)
        if n >= 2 and all(len(v) == len(sps[0]) for v in sps):
            try:
                q["sp"] = [round(fn(*[v[i] for v in sps]), 6) for i in range(n)]
            except (TypeError, ValueError, ZeroDivisionError):
                pass
        out[sym] = q

    usd, eur, cny = g("KRW=X"), g("EURUSD=X"), g("_CNY")
    make("EURKRW=X", "원/유로", lambda a, b: a * b, [usd, eur])
    make("CNYKRW=X", "원/위안", lambda a, b: a / b, [usd, cny])
    make("DX-Y.NYB", "달러인덱스", dollar_index,
         [eur, g("JPY=X"), g("_GBP"), g("_CAD"), g("_SEK"), g("_CHF")])
    return out


# ---------------------------------------------------------------- 기간 차트 (상세 창의 1일 캔들·1주·1달) — 누를 때만 부른다
# 점 하나 = (epoch, 시가, 고가, 저가, 종가). 시가·고가·저가가 없으면 종가로 채움.
WEEK_CACHE = os.path.join(DATA_DIR, "kis-week-ohlc.json")


def _bar(t, o, h, l, c):
    c = _num(c)
    if not t or c is None:
        return None
    o, h, l = _num(o), _num(h), _num(l)
    o = c if o is None or o <= 0 else o
    h = max(x for x in (h, o, c) if x is not None and x > 0)
    l = min(x for x in (l, o, c) if x is not None and x > 0)
    return (int(t), o, h, l, c)


def _first(r, *names):
    for n in names:
        if r.get(n) not in (None, ""):
            return r.get(n)
    return None


def bucket(bars, sec):
    """1분봉 등을 sec초 봉으로 묶음"""
    out = {}
    for b in sorted(x for x in bars if x):
        key = b[0] // sec
        if key not in out:
            out[key] = [key * sec, b[1], b[2], b[3], b[4]]
        else:
            o = out[key]
            o[2], o[3], o[4] = max(o[2], b[2]), min(o[3], b[3]), b[4]
    return [tuple(out[k]) for k in sorted(out)]


def _recent_weekdays(n=7):
    d = now_kst().date()
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def kr_stock_day(k, code, ds):
    """국내 종목 하루치 1분봉 (주식일별분봉조회, 120개씩 최대 4번)"""
    seen, bars, cursor = set(), [], "153000"
    for _ in range(4):
        try:
            dd, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice", "FHKST03010230",
                          {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code, "FID_INPUT_HOUR_1": cursor,
                           "FID_INPUT_DATE_1": ds, "FID_PW_DATA_INCU_YN": "N", "FID_FAKE_TICK_INCU_YN": ""})
        except Exception:  # noqa: BLE001
            break
        rows = [r for r in (dd.get("output2") or []) if r.get("stck_bsop_date") == ds]
        if not rows:
            break
        oldest = "235959"
        for r in rows:
            hm = str(r.get("stck_cntg_hour") or "").zfill(6)
            if hm in seen:
                continue
            seen.add(hm)
            b = _bar(_epoch_kst(ds, hm), r.get("stck_oprc"), r.get("stck_hgpr"), r.get("stck_lwpr"), r.get("stck_prpr"))
            if b:
                bars.append(b)
                oldest = min(oldest, hm)
        if oldest <= "090000" or oldest == "235959":
            break
        cursor = (datetime.strptime(oldest, "%H%M%S") - timedelta(minutes=1)).strftime("%H%M%S")
    return bars


def kr_stock_today(k, code):
    for d in _recent_weekdays(4):  # 장 시작 전·휴일이면 가장 최근 거래일
        bars = kr_stock_day(k, code, d.strftime("%Y%m%d"))
        if bars:
            return bucket(bars, 300)
    return []


def kr_stock_week(k, code, days=5):
    """국내 종목 최근 5거래일 30분봉. 지난 날은 파일에 저장해 다시 받지 않음."""
    from common import save_json
    cache = load_json(WEEK_CACHE, {}) or {}
    today = now_kst().strftime("%Y%m%d")
    pts, got = [], 0
    for d in _recent_weekdays(8):
        if got >= days:
            break
        ds = d.strftime("%Y%m%d")
        key = code + ":" + ds
        if key in cache and ds != today:
            day_pts = [tuple(x) for x in cache[key]]
        else:
            day_pts = bucket(kr_stock_day(k, code, ds), 1800)
            if ds != today and day_pts:
                cache[key] = [list(x) for x in day_pts]
        if day_pts:
            got += 1
            pts += day_pts
    cut = (now_kst() - timedelta(days=12)).strftime("%Y%m%d")
    save_json(WEEK_CACHE, {kk: v for kk, v in cache.items() if kk.split(":")[-1] >= cut})
    return sorted(pts)


def kr_stock_daily(k, code, days=45):
    end = now_kst()
    d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice", "FHKST03010100",
                 {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": (end - timedelta(days=days)).strftime("%Y%m%d"),
                  "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
    out = [_bar(_epoch_kst(r.get("stck_bsop_date"), "153000"), r.get("stck_oprc"), r.get("stck_hgpr"), r.get("stck_lwpr"), r.get("stck_clpr"))
           for r in (d.get("output2") or []) if r.get("stck_bsop_date")]
    return sorted(b for b in out if b)


def kr_index_minutes(k, code, sec):
    """업종 분봉 (sec초 간격, 과거 포함)"""
    d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-time-indexchartprice", "FHKUP03500200",
                 {"FID_COND_MRKT_DIV_CODE": "U", "FID_ETC_CLS_CODE": "0", "FID_INPUT_ISCD": code, "FID_INPUT_HOUR_1": str(sec), "FID_PW_DATA_INCU_YN": "Y"})
    out = [_bar(_epoch_kst(r.get("stck_bsop_date"), str(r.get("stck_cntg_hour") or "").zfill(6)),
                r.get("bstp_nmix_oprc"), r.get("bstp_nmix_hgpr"), r.get("bstp_nmix_lwpr"), r.get("bstp_nmix_prpr")) for r in (d.get("output2") or [])]
    return sorted(b for b in out if b)


def _last_days(bars, n):
    days = sorted(set(datetime.fromtimestamp(b[0], KST).strftime("%Y%m%d") for b in bars))[-n:]
    return [b for b in bars if datetime.fromtimestamp(b[0], KST).strftime("%Y%m%d") in days]


def kr_index_today(k, code):
    return _last_days(kr_index_minutes(k, code, 300), 1)


def kr_index_week(k, code):
    return _last_days(kr_index_minutes(k, code, 1800), 5)


def _vol(r, on):
    """거래량도 달라고 했을 때만 봉 끝에 붙인다"""
    return (_num(r.get("acml_vol")) or 0,) if on else ()


def kr_index_daily(k, code, days=45, end=None, vol=False):
    end = end or now_kst()
    d, _ = k.get("/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice", "FHKUP03500100",
                 {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": (end - timedelta(days=days)).strftime("%Y%m%d"),
                  "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"})
    out = [(_bar(_epoch_kst(r.get("stck_bsop_date"), "153000"), r.get("bstp_nmix_oprc"), r.get("bstp_nmix_hgpr"), r.get("bstp_nmix_lwpr"), r.get("bstp_nmix_prpr")), r)
           for r in (d.get("output2") or []) if r.get("stck_bsop_date")]
    return sorted(b + _vol(r, vol) for b, r in out if b)


def us_bars(k, excd, symb, nmin, days):
    """미국 종목 분봉 120개 → 최근 days 거래일"""
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-itemchartprice", "HHDFS76950200",
                 {"AUTH": "", "EXCD": excd, "SYMB": symb, "NMIN": str(nmin), "PINC": "1", "NEXT": "", "NREC": "120", "FILL": "", "KEYB": ""})
    rows = d.get("output2") or []
    keep = set(sorted(set(str(r.get("xymd") or "") for r in rows))[-days:])
    out = [_bar(_epoch_kst(r.get("kymd"), str(r.get("khms") or "").zfill(6)), r.get("open"), r.get("high"), r.get("low"), r.get("last"))
           for r in rows if str(r.get("xymd") or "") in keep]
    return sorted(b for b in out if b)


def us_daily(k, excd, symb):
    d, _ = k.get("/uapi/overseas-price/v1/quotations/dailyprice", "HHDFS76240000",
                 {"AUTH": "", "EXCD": excd, "SYMB": symb, "GUBN": "0", "BYMD": "", "MODP": "1"})
    out = [_bar(_epoch_kst(r.get("xymd"), "060000"), r.get("open"), r.get("high"), r.get("low"), r.get("clos")) for r in (d.get("output2") or [])]
    return sorted(b for b in out if b)[-23:]


def _div_for(cls, code):
    return (load_json(DIV_FILE, {}) or {}).get(code) or DIV_OF.get(cls, ["N"])[0]


def overseas_today(k, cls, code):
    """해외지수·환율 오늘 분봉 → 5분 캔들 (금리·원자재는 분봉이 없어 빈 목록)"""
    div = _div_for(cls, code)
    if div not in ("N", "X"):
        return []
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-time-indexchartprice", "FHKST03030200",
                 {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_HOUR_CLS_CODE": "0", "FID_PW_DATA_INCU_YN": "N"})
    rows = d.get("output2") or []
    out = [_bar(_epoch_kst(r.get("stck_bsop_date"), str(r.get("stck_cntg_hour") or "").zfill(6)),
                _first(r, "optn_oprc", "ovrs_nmix_oprc", "ovrs_prod_oprc"), _first(r, "optn_hgpr", "ovrs_nmix_hgpr", "ovrs_prod_hgpr"),
                _first(r, "optn_lwpr", "ovrs_nmix_lwpr", "ovrs_prod_lwpr"), _first(r, "optn_prpr", "ovrs_nmix_prpr")) for r in rows]
    return bucket(_last_days(sorted(b for b in out if b), 1), 300)


def overseas_daily(k, cls, code, days=45, end=None, vol=False):
    today = end or now_kst()
    d, _ = k.get("/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "FHKST03030100",
                 {"FID_COND_MRKT_DIV_CODE": _div_for(cls, code), "FID_INPUT_ISCD": code, "FID_PERIOD_DIV_CODE": "D",
                  "FID_INPUT_DATE_1": (today - timedelta(days=days)).strftime("%Y%m%d"), "FID_INPUT_DATE_2": today.strftime("%Y%m%d")})
    out = [(_bar(_epoch_kst(r.get("stck_bsop_date"), "070000"), _first(r, "ovrs_nmix_oprc", "ovrs_prod_oprc"), _first(r, "ovrs_nmix_hgpr", "ovrs_prod_hgpr"),
                 _first(r, "ovrs_nmix_lwpr", "ovrs_prod_lwpr"), r.get("ovrs_nmix_prpr")), r) for r in (d.get("output2") or [])]
    return sorted(b + _vol(r, vol) for b, r in out if b)


# ---------------------------------------------------------------- 선물 미결제약정
KR_FUT = [("K200", "", "코스피200 선물"), ("MINI", "MKI", "미니 코스피200 선물"), ("KQ150", "KQI", "코스닥150 선물")]
COT_PRODS = [("ES", "S&P500 E-mini", "us"), ("NQ", "나스닥100 E-mini", "us"), ("YM", "다우 E-mini", "us"), ("VX", "VIX 선물", "us"),
             ("ZN", "미 10년물 국채", "fx"), ("CL", "WTI 원유", "fx"), ("GC", "금", "fx"), ("6E", "유로 FX", "fx"), ("6J", "엔 FX", "fx")]


def kr_futures_oi(k):
    """국내 지수선물 전광판(월물별) → 상품별 미결제 합계·근월물. 한 상품에 한 번 부름."""
    out = []
    for pid, cls, name in KR_FUT:
        try:
            d, _ = k.get("/uapi/domestic-futureoption/v1/quotations/display-board-futures", "FHPIF05030200",
                         {"FID_COND_MRKT_DIV_CODE": "F", "FID_COND_SCR_DIV_CODE": "20503", "FID_COND_MRKT_CLS_CODE": cls})
        except Exception as e:  # noqa: BLE001
            out.append({"id": pid, "name": name, "error": str(e)[:120]})
            continue
        rows = [r for r in (d.get("output") or d.get("output1") or []) if _num(r.get("hts_otst_stpl_qty")) is not None]
        rows = [r for r in rows if "SP" not in str(r.get("hts_kor_isnm") or "") and "스프레드" not in str(r.get("hts_kor_isnm") or "")]
        if not rows:
            out.append({"id": pid, "name": name, "error": "자료 없음"})
            continue
        rows.sort(key=lambda r: _num(r.get("hts_rmnn_dynu")) if _num(r.get("hts_rmnn_dynu")) is not None else 9999)
        f = rows[0]
        out.append({"id": pid, "name": name, "total": int(sum(_num(r.get("hts_otst_stpl_qty")) or 0 for r in rows)),
                    "front": {"code": f.get("futs_shrn_iscd"), "name": f.get("hts_kor_isnm"), "oi": int(_num(f.get("hts_otst_stpl_qty")) or 0),
                              "price": _num(f.get("futs_prpr")), "chp": _num(f.get("futs_prdy_ctrt")), "days": _num(f.get("hts_rmnn_dynu"))},
                    "months": len(rows)})
    return out


def front_oi_change(k, code):
    """근월물 미결제 전일 대비 (선물옵션 시세)"""
    d, _ = k.get("/uapi/domestic-futureoption/v1/quotations/inquire-price", "FHMIF10000000",
                 {"FID_COND_MRKT_DIV_CODE": "F", "FID_INPUT_ISCD": code})
    o = d.get("output1") or {}
    return _num(o.get("hts_otst_stpl_qty")), _num(o.get("otst_stpl_qty_icdc"))


def cot_history(k, prod, pages=2):
    """CFTC 주간 미결제약정(투자자별) — 해외선물 미결제추이. 최근 주부터."""
    rows, cts, cont = [], "", ""
    for _ in range(pages):
        d, nxt = k.get("/uapi/overseas-futureoption/v1/quotations/investor-unpd-trend", "HHDDB95030000",
                       {"PROD_ISCD": prod, "BSOP_DATE": now_kst().strftime("%Y%m%d"), "UPMU_GUBUN": "0", "CTS_KEY": cts}, cont)
        part = d.get("output2") or []
        if isinstance(part, dict):
            part = [part]
        rows += part
        cts = str((d.get("output1") or {}).get("cts_key") or "").strip() if isinstance(d.get("output1"), dict) else ""
        if nxt not in ("M", "F") or not part:
            break
        cont = "N"
    out = {}
    for r in rows:
        ds = str(r.get("bsop_date") or "")
        oi = _num(r.get("hts_otst_smtn"))
        if len(ds) != 8 or oi is None:
            continue
        g = lambda n: int(_num(r.get(n)) or 0)  # noqa: E731
        out[ds] = {"oi": int(oi), "spec_l": g("bidp_spec"), "spec_s": g("askp_spec"), "spread": g("spread_spec"),
                   "hedge_l": g("bidp_hedge"), "hedge_s": g("askp_hedge")}
    return out
