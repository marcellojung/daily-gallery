#!/usr/bin/env python3
"""투자 탭 시세·뉴스 수집 (Python 3.9 호환, 표준 라이브러리만 사용).

  python3 scripts/market.py                       # 시세·뉴스를 새로 받아 data/market-data.js에 쓰기
  python3 scripts/market.py add kr 005930 삼성전자  # 관심종목 추가 (kr | us | fx)
  python3 scripts/market.py remove us NVDA         # 관심종목 삭제
  python3 scripts/market.py --json < 요청.json      # 앱(투자 탭)이 부르는 길: 결과 JSON을 표준출력으로

데이터 출처
  - 시세: 한국투자증권 Open API가 먼저(kis.env에 키가 있을 때 — 국내 지수·주식, 미국 주식·ETF, 해외지수·환율·금리·원자재),
          한투에서 못 받은 것만 Yahoo Finance 차트 API(키 없음, 비공식 · 최대 15~20분 지연)
  python3 scripts/market.py kis-check           # 한투 연결·종목코드 확인
  - 뉴스: Google 뉴스 RSS (한국어)
  - 브리핑: 가장 최근 시황 인포그래픽(infographics/날짜.html)의 헤드라인·핵심 카드·볼 것
  - 한국 금리(선택): 한국은행 ECOS Open API — settings.json의 "ecos_api_key"가 있을 때만
관심종목은 watchlist.json(직접 고쳐도 됨), 바구니(히트맵) 종목은 아래 BASKET_* 에서 고친다.
"""
import fcntl
import html
import json
import math
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, INFOGRAPHIC_DIR, KST, ROOT, load_json, now_kst, save_json  # noqa: E402
import bars  # noqa: E402
import common  # noqa: E402
import intraday  # noqa: E402
import kis  # noqa: E402
import kisfut  # noqa: E402
import ustreasury  # noqa: E402
import marketdb  # noqa: E402
import tradesig  # noqa: E402
import viewproof  # noqa: E402
import viewsig  # noqa: E402
import flow  # noqa: E402
import morning  # noqa: E402
import pricealert  # noqa: E402

OUT_JS = os.path.join(DATA_DIR, "market-data.js")
CACHE = os.path.join(DATA_DIR, "market-cache.json")
LOCK = os.path.join(DATA_DIR, "market.lock")
ECOS_CACHE = os.path.join(DATA_DIR, "ecos-cache.json")
LOG = os.path.join(DATA_DIR, "market.log")
WATCHLIST = os.path.join(ROOT, "watchlist.json")
SETTINGS = os.path.join(ROOT, "settings.json")

# 주기·출처는 settings.json(관리 탭)에서 읽는다 → apply_settings()
FRESH_SEC = 45       # 갱신 주기 - 15초: 이보다 최근에 받았으면 (자동 갱신 때) 다시 받지 않음
MIN_FORCE_SEC = 15   # '새로고침'을 연달아 눌러도 15초 안에는 다시 받지 않음
NEWS_SEC = 1800      # 뉴스 주기 (관리 탭 '뉴스 갱신 주기', 기본 30분)
NEWS_RETRY_SEC = 300  # 한 분류라도 못 받았으면 5분 뒤 다시
YAHOO_SEC = 180      # 한투·업비트에 없는 몇 종목만 Yahoo로
YAHOO_PAUSE = 900    # Yahoo가 429(요청 너무 많음)를 주면 쉬는 시간
SRC = {"kis": True, "upbit": True, "yahoo": True}


def apply_settings():
    global FRESH_SEC, NEWS_SEC, YAHOO_SEC, YAHOO_PAUSE, CRYPTO_TOP
    c = common.settings()
    FRESH_SEC = max(15, c["market_period_sec"] - 15)
    NEWS_SEC, YAHOO_SEC, YAHOO_PAUSE = c["market_news_sec"], c["market_yahoo_sec"], c["market_yahoo_pause_sec"]
    CRYPTO_TOP = c["crypto_top"]
    kis.INTERVAL = c["kis_interval"]
    SRC.update(kis=c["source_kis"], upbit=c["source_upbit"], yahoo=c["source_yahoo"])
    return c
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
CURL = "/usr/bin/curl" if os.path.exists("/usr/bin/curl") else "curl"
SYMBOL_RE = re.compile(r"^[A-Za-z0-9.^=\-]{1,24}$")

# ---------------------------------------------------------------- 보여 줄 종목들
INDICES_KR = [["^KS11", "코스피"], ["^KQ11", "코스닥"], ["^KS200", "코스피 200"]]
INDICES_US = [["^GSPC", "S&P 500"], ["^IXIC", "나스닥"], ["^DJI", "다우"], ["^SOX", "반도체지수 SOX"],
              ["IWM", "러셀2000 ETF"], ["^VIX", "VIX 변동성"], ["ES=F", "S&P500 선물"], ["NQ=F", "나스닥100 선물"]]
INDICES_GLOBAL = [["^N225", "닛케이 225"], ["000001.SS", "상해종합"], ["^HSI", "항셍"], ["^TWII", "대만 가권"],
                  ["^STOXX50E", "유로스톡스 50"], ["^GDAXI", "독일 DAX"], ["^FTSE", "영국 FTSE 100"]]
# [심볼, 이름, 만기(년)] — 美 국채 금리 곡선
RATES_US = [["US1Y", "美 1년", 1], ["UST2Y", "美 2년", 2], ["UST5Y", "美 5년", 5], ["^TNX", "美 10년", 10], ["^TYX", "美 30년", 30]]
# 곡선 밖에 같이 보여 줄 금리
RATES_OTHER = [["US-FF", "美 연방기금금리"], ["JP10Y", "日 10년 국채"]]
# [심볼, 이름, 곱할 값]
FX = [["KRW=X", "원/달러", 1], ["JPYKRW=X", "원/100엔", 100], ["EURKRW=X", "원/유로", 1], ["CNYKRW=X", "원/위안", 1],
      ["DX-Y.NYB", "달러인덱스", 1], ["JPY=X", "엔/달러", 1], ["EURUSD=X", "달러/유로", 1]]
FX_UNIT = {x[0]: x[2] for x in FX}  # 화면에 보여 줄 때 곱하는 수
ALERT_SKIP_SEC = 300  # 이 안에 앱이 시세를 받았으면 예약 실행의 가격 알림 확인은 건너뜀
# [심볼, 이름, 분류, 단위]
# 한투 해외지수 목록에 있는 원자재만 (천연가스는 한투에 없고 Yahoo가 계속 막혀 뺌)
CMDTY = [["CL=F", "WTI 원유", "에너지", "$/배럴"], ["BZ=F", "브렌트유", "에너지", "$/배럴"], ["DUBAI", "두바이유", "에너지", "$/배럴 · 현물"],
         ["GC=F", "금", "귀금속", "$/온스 · COMEX"], ["SI=F", "은", "귀금속", "$/온스 · COMEX"],
         ["LME-CU", "구리", "산업금속", "$/톤 · LME 현물"], ["LME-AL", "알루미늄", "산업금속", "$/톤 · LME 현물"],
         ["LME-ZN", "아연", "산업금속", "$/톤 · LME 현물"], ["ZC=F", "옥수수", "농산물", "¢/부셸 · CBOT"],
         ["KC=F", "커피", "농산물", "¢/파운드 · NYBOT"], ["COTTON", "면화", "농산물", "¢/파운드 · NYBOT"]]
# 경제지표 화면 10장(산업·기업)에서만 쓰는 종목
ECO_STOCKS = [["LIT", "리튬·배터리 ETF (LIT)"], ["086520.KQ", "에코프로"], ["066970.KS", "엘앤에프"], ["161390.KS", "한국타이어앤테크놀로지"]]
# 경제지표 10장에서 "52주 최고보다"를 보여 줄 국내 종목
ECO_KR_H52 = ["005930.KS", "000660.KS", "373220.KS", "006400.KS", "247540.KQ", "086520.KQ", "066970.KS", "161390.KS"]
# 가상자산: 업비트 공개 시세(키 없음, 원화)
CRYPTO = [["KRW-BTC", "비트코인"], ["KRW-ETH", "이더리움"], ["KRW-XRP", "엑스알피"], ["KRW-SOL", "솔라나"]]
CRYPTO_TOP = 30       # 가상자산 히트맵·거래대금 순위에 쓰는 업비트 원화 마켓 수
# 한투·업비트에서만 받는 것 (Yahoo에 같은 심볼이 없음)
NO_YAHOO = {"UST2Y", "UST5Y", "US1Y", "US-FF", "JP10Y", "DUBAI", "LME-CU", "LME-AL", "LME-ZN", "COTTON"}
UPBIT_RE = re.compile(r"^KRW-[A-Z0-9]{2,10}$")
CRYPTO_MIGRATE = {"BTC-USD": "KRW-BTC", "ETH-USD": "KRW-ETH", "XRP-USD": "KRW-XRP", "SOL-USD": "KRW-SOL"}
BOND_ETF = [["TLT", "美 장기채 20년+ (TLT)"], ["IEF", "美 중기채 7-10년 (IEF)"], ["SHY", "美 단기채 1-3년 (SHY)"],
            ["TIP", "물가연동채 (TIP)"], ["LQD", "투자등급 회사채 (LQD)"], ["HYG", "하이일드 (HYG)"]]
# 히트맵 바구니: [심볼, 이름, 업종, 비중(대략적인 시가총액 크기, 칸 넓이에만 씀)]
BASKET_KR = [
    ["005930.KS", "삼성전자", "반도체", 30], ["000660.KS", "SK하이닉스", "반도체", 20], ["042700.KS", "한미반도체", "반도체", 1.4],
    ["373220.KS", "LG에너지솔루션", "2차전지·소재", 5], ["006400.KS", "삼성SDI", "2차전지·소재", 1.5], ["051910.KS", "LG화학", "2차전지·소재", 1.5],
    ["005490.KS", "POSCO홀딩스", "2차전지·소재", 1.8], ["247540.KQ", "에코프로비엠", "2차전지·소재", 1.2],
    ["207940.KS", "삼성바이오로직스", "바이오", 5], ["068270.KS", "셀트리온", "바이오", 2.5], ["196170.KQ", "알테오젠", "바이오", 1.5],
    ["005380.KS", "현대차", "자동차", 3.5], ["000270.KS", "기아", "자동차", 2.8], ["012330.KS", "현대모비스", "자동차", 1.8],
    ["105560.KS", "KB금융", "금융", 2.8], ["055550.KS", "신한지주", "금융", 2.0], ["086790.KS", "하나금융지주", "금융", 1.4],
    ["138040.KS", "메리츠금융지주", "금융", 1.4], ["032830.KS", "삼성생명", "금융", 1.5],
    ["035420.KS", "NAVER", "인터넷·게임", 2.0], ["035720.KS", "카카오", "인터넷·게임", 1.4], ["259960.KS", "크래프톤", "인터넷·게임", 1.0],
    ["012450.KS", "한화에어로스페이스", "방산·조선", 3.0], ["329180.KS", "HD현대중공업", "방산·조선", 2.5], ["009540.KS", "HD한국조선해양", "방산·조선", 1.5],
    ["034020.KS", "두산에너빌리티", "산업재·유틸", 2.2], ["028260.KS", "삼성물산", "산업재·유틸", 2.0], ["015760.KS", "한국전력", "산업재·유틸", 1.5],
    ["010130.KS", "고려아연", "산업재·유틸", 1.0], ["402340.KS", "SK스퀘어", "산업재·유틸", 1.6],
]
BASKET_US = [
    ["NVDA", "엔비디아", "기술", 15], ["AAPL", "애플", "기술", 13], ["MSFT", "마이크로소프트", "기술", 13], ["AVGO", "브로드컴", "기술", 6],
    ["ORCL", "오라클", "기술", 2.5], ["PLTR", "팔란티어", "기술", 2.0], ["AMD", "AMD", "기술", 1.6], ["MU", "마이크론", "기술", 1.3],
    ["GOOGL", "알파벳", "커뮤니케이션", 9], ["META", "메타", "커뮤니케이션", 6], ["NFLX", "넷플릭스", "커뮤니케이션", 1.6],
    ["AMZN", "아마존", "소비재", 9], ["TSLA", "테슬라", "소비재", 5], ["WMT", "월마트", "소비재", 2.5], ["COST", "코스트코", "소비재", 1.6],
    ["BRK-B", "버크셔 해서웨이", "금융", 4], ["JPM", "JP모건", "금융", 2.8], ["V", "비자", "금융", 2.4], ["MA", "마스터카드", "금융", 2.0],
    ["LLY", "일라이 릴리", "헬스케어", 3.0], ["UNH", "유나이티드헬스", "헬스케어", 1.5], ["JNJ", "존슨앤드존슨", "헬스케어", 1.5],
    ["XOM", "엑슨모빌", "에너지", 1.8], ["CVX", "셰브론", "에너지", 1.1],
]
DEFAULT_WATCH = {
    "kr": [{"symbol": "005930.KS", "name": "삼성전자"}, {"symbol": "000660.KS", "name": "SK하이닉스"},
           {"symbol": "005380.KS", "name": "현대차"}, {"symbol": "012450.KS", "name": "한화에어로스페이스"},
           {"symbol": "035420.KS", "name": "NAVER"}],
    "us": [{"symbol": "NVDA", "name": "엔비디아"}, {"symbol": "MU", "name": "마이크론"}, {"symbol": "AVGO", "name": "브로드컴"},
           {"symbol": "TSLA", "name": "테슬라"}, {"symbol": "PLTR", "name": "팔란티어"}],
    "fx": [{"symbol": "GC=F", "name": "금"}, {"symbol": "CL=F", "name": "WTI 원유"}, {"symbol": "TLT", "name": "美 장기채 TLT"},
           ],
    "cr": [{"symbol": "KRW-BTC", "name": "비트코인"}, {"symbol": "KRW-ETH", "name": "이더리움"}, {"symbol": "KRW-XRP", "name": "엑스알피(리플)"},
           {"symbol": "KRW-SOL", "name": "솔라나"}],
}
# 뉴스: [분류, 검색어]
NEWS_QUERIES = [["kr", "코스피 OR 코스닥 증시"], ["us", "뉴욕증시 OR 나스닥 OR 월가"], ["fx", "국채 금리 OR 환율 OR 유가 OR 금값"],
                ["cr", "비트코인 OR 이더리움 OR 가상자산"]]
# 한국은행 ECOS 시장금리(일별, 817Y002): [항목코드, 이름]
ECOS_ITEMS = [["010200000", "국고채 3년"], ["010210000", "국고채 10년"], ["010300000", "회사채 3년 AA-"], ["010502000", "CD 91일"]]
YIELD_SYMBOLS = {"^IRX", "^FVX", "^TNX", "^TYX"}
STALE_MAX = 86400     # 지난 값을 보여 줄 최대 시간(초)
YAHOO_STATE = os.path.join(DATA_DIR, "yahoo-state.json")


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_kst().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def curl(url, timeout=12):
    r = subprocess.run([CURL, "-sSL", "--compressed", "--max-time", str(timeout), "-A", UA,
                        "-H", "Accept: application/json,text/xml,*/*", "-H", "Accept-Language: ko-KR,ko;q=0.9,en;q=0.8",
                        "-w", "\n%{http_code}", url], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:160]))
    body, _, code = r.stdout.decode("utf-8", "ignore").rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError("HTTP %s" % code)
    return body


# ---------------------------------------------------------------- 시세 (Yahoo Finance)
def _num(v, nd=4):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)


def _sig(v, digits=6):
    """선(스파크라인)용: 유효숫자 6자리로 줄여 파일 크기를 줄인다."""
    if v is None:
        return None
    if v == 0:
        return 0
    return round(v, max(0, digits - 1 - int(math.floor(math.log10(abs(v))))))


def parse_chart(sym, text):
    j = json.loads(text)
    chart = j.get("chart") or {}
    res = chart.get("result") or []
    if not res:
        err = chart.get("error") or {}
        raise RuntimeError(err.get("description") or err.get("code") or "결과 없음")
    r = res[0]
    m = r.get("meta") or {}
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0] or {}
    closes = q.get("close") or []
    pts = [(t, c) for t, c in zip(ts, closes) if c is not None]
    price = m.get("regularMarketPrice")
    if price is None and pts:
        price = pts[-1][1]
    prev = m.get("previousClose")
    if prev is None:
        prev = m.get("chartPreviousClose")
    if price is None:
        raise RuntimeError("가격 없음")
    scale = 1.0
    if sym in YIELD_SYMBOLS and price > 20:  # 예전 방식(×10) 표기 대비
        scale = 0.1
    price *= scale
    prev = prev * scale if prev is not None else None
    period = (m.get("currentTradingPeriod") or {})
    reg = period.get("regular") or {}
    rs, re_ = reg.get("start"), reg.get("end")
    now = time.time()
    state = "closed"
    for key, name in (("pre", "pre"), ("regular", "open"), ("post", "post")):
        p = period.get(key) or {}
        if p.get("start") and p.get("end") and p["start"] <= now < p["end"]:
            state = name
    # 24시간 시장(선물·환율·코인)은 마지막 체결이 15분 안이면 '거래 중'
    last_t = m.get("regularMarketTime") or (pts[-1][0] if pts else None)
    if state == "closed" and last_t and now - last_t < 900 and (sym.endswith("=F") or sym.endswith("=X") or sym.endswith("-USD") or sym == "DX-Y.NYB"):
        state = "open"
    # 선(스파크라인): 최대 90점, x는 정규장 안의 위치(0~1)
    step = max(1, int(math.ceil(len(pts) / 90.0)))
    pts_s = pts[::step]
    if pts and pts_s[-1] != pts[-1]:
        pts_s.append(pts[-1])
    sp = [_sig(c * scale) for _, c in pts_s]
    sx = None
    if rs and re_ and re_ > rs and pts_s and pts_s[0][0] >= rs - 600:
        sx = [round(min(1.0, max(0.0, (t - rs) / float(re_ - rs))), 4) for t, _ in pts_s]
    chg = price - prev if prev not in (None, 0) else None
    chp = chg / prev * 100 if chg is not None else None
    hi, lo = m.get("regularMarketDayHigh"), m.get("regularMarketDayLow")
    if (hi is None or lo is None) and sp:
        hi, lo = max(sp), min(sp)
    else:
        hi = hi * scale if hi is not None else None
        lo = lo * scale if lo is not None else None
    return {
        "s": sym, "yn": m.get("shortName") or m.get("longName") or "", "cur": m.get("currency") or "",
        "ex": m.get("exchangeName") or m.get("fullExchangeName") or "", "type": m.get("instrumentType") or "",
        "p": _num(price), "pc": _num(prev), "ch": _num(chg), "chp": _num(chp, 3),
        "hi": _num(hi), "lo": _num(lo),
        "h52": _num((m.get("fiftyTwoWeekHigh") or 0) * scale or None), "l52": _num((m.get("fiftyTwoWeekLow") or 0) * scale or None),
        "vol": m.get("regularMarketVolume"), "t": last_t, "st": state, "rs": rs, "re": re_,
        "tz": m.get("exchangeTimezoneName") or "", "sp": sp, "sx": sx,
    }


def fetch_quote(sym):
    last = None
    for host in ("query1", "query2"):
        url = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=5m&includePrePost=false" % (host, quote(sym, safe=""))
        try:
            return parse_chart(sym, curl(url))
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(str(last))


def fetch_quotes(symbols):
    quotes, errors = {}, {}

    def one(sym):
        try:
            return sym, fetch_quote(sym), None
        except Exception as e:  # noqa: BLE001
            return sym, None, str(e)[:160]

    with ThreadPoolExecutor(max_workers=8) as ex:
        for sym, q, err in ex.map(one, symbols):
            if q:
                quotes[sym] = q
            else:
                errors[sym] = err
    return quotes, errors


# ---------------------------------------------------------------- 뉴스 (Google 뉴스 RSS)
# ---------------------------------------------------------------- 가상자산 (업비트 공개 API, 키 없음)
UPBIT_MARKETS = os.path.join(DATA_DIR, "upbit-markets.json")


def upbit_markets():
    """업비트 마켓 목록 + 한글 이름 (하루 한 번)"""
    c = load_json(UPBIT_MARKETS, None)
    if c and time.time() - c.get("_at", 0) < 86400:
        return c["rows"]
    try:
        rows = [{"m": r["market"], "k": r.get("korean_name", ""), "e": r.get("english_name", "")}
                for r in json.loads(curl("https://api.upbit.com/v1/market/all?isDetails=false")) if r.get("market")]
        save_json(UPBIT_MARKETS, {"_at": time.time(), "rows": rows})
        return rows
    except Exception:  # noqa: BLE001
        return (c or {}).get("rows") or []


def _upbit_q(r, name):
    s = r.get("market")
    p, pc = _num(r.get("trade_price")), _num(r.get("prev_closing_price"))
    ch = p - pc if p is not None and pc else None
    return {"s": s, "yn": name or s, "cur": "KRW", "ex": "업비트", "type": "CRYPTO", "src": "upbit", "p": p, "pc": pc,
            "ch": _num(ch), "chp": _num(ch / pc * 100, 3) if ch is not None else None,
            "hi": _num(r.get("high_price")), "lo": _num(r.get("low_price")),
            "h52": _num(r.get("highest_52_week_price")), "l52": _num(r.get("lowest_52_week_price")),
            "vol": r.get("acc_trade_volume_24h"), "tv": _num(r.get("acc_trade_price_24h"), 0),
            "t": int((r.get("trade_timestamp") or r.get("timestamp") or time.time() * 1000) / 1000),
            "st": "open", "rs": None, "re": None, "tz": "Asia/Seoul", "sp": [], "sx": None}


def _upbit_candles(q):
    """오늘 09시(업비트의 '전일 종가' 기준 시각)부터의 5분봉"""
    cs = json.loads(curl("https://api.upbit.com/v1/candles/minutes/5?market=%s&count=200" % q["s"]))
    n = now_kst()
    start = n.replace(hour=9, minute=0, second=0, microsecond=0)
    if n.hour < 9:
        start -= timedelta(days=1)
    rs = int(start.timestamp())
    pts = []
    for c in cs if isinstance(cs, list) else []:
        try:
            t = int(datetime.strptime(c["candle_date_time_kst"][:16], "%Y-%m-%dT%H:%M").replace(tzinfo=KST).timestamp())
        except (KeyError, ValueError, TypeError):
            continue
        v = _num(c.get("trade_price"))
        if v is not None and t >= rs:
            pts.append((t, v))
    pts.sort()
    q["sp"] = [_sig(v) for _, v in pts]
    q["sx"] = [round(min(1.0, (t - rs) / 86400.0), 4) for t, _ in pts] or None
    q["rs"], q["re"] = rs, rs + 86400


# 시가총액: 업비트에는 없어서 CoinGecko(무료, 키 없음)에서 유통량을 1시간에 한 번 받아 업비트 가격과 곱한다
COINGECKO = "https://api.coingecko.com/api/v3/coins/markets?vs_currency=krw&order=market_cap_desc&per_page=250&page=1"
CG_CACHE = os.path.join(DATA_DIR, "coingecko-mcap.json")
STABLES = {"USDT", "USDC", "DAI", "USDE", "USDS", "FDUSD", "TUSD", "PYUSD", "USD1", "USDD", "BUSD", "USDP", "GUSD", "FRAX", "RLUSD", "EURC"}


def coin_mcaps():
    """{심볼: {supply, mcap, rank, name}} — 같은 심볼이 여럿이면 시가총액이 가장 큰 것"""
    c = load_json(CG_CACHE, None)
    if c and time.time() - c.get("_at", 0) < 3600:
        return c["rows"], c["_at"]
    try:
        rows = json.loads(curl(COINGECKO, timeout=15))
        out = {}
        for r in rows if isinstance(rows, list) else []:
            sym = str(r.get("symbol") or "").upper()
            if sym and sym not in out and r.get("market_cap"):
                out[sym] = {"supply": r.get("circulating_supply"), "mcap": r.get("market_cap"), "rank": r.get("market_cap_rank"), "name": r.get("name")}
        if out:
            save_json(CG_CACHE, {"_at": time.time(), "rows": out})
            return out, time.time()
    except Exception as e:  # noqa: BLE001
        log("coingecko 실패: %s" % str(e)[:100])
    return (c or {}).get("rows") or {}, (c or {}).get("_at")


def fetch_upbit(syms, detail=(), usdkrw=None):
    """업비트 원화 마켓 전체 시세(100개씩 2~3번) + 김치 프리미엄 + 주요·관심 코인 5분봉.
    돌려주는 것: (시세, 오류, 가상자산 요약)"""
    quotes, errors = {}, {}
    markets = upbit_markets()
    names = {r["m"]: r["k"] for r in markets}
    want = set(s for s in syms if UPBIT_RE.match(s))
    krw = [r["m"] for r in markets if r["m"].startswith("KRW-")] or sorted(want)
    rows = []
    try:
        for i in range(0, len(krw), 100):
            rows += json.loads(curl("https://api.upbit.com/v1/ticker?markets=" + ",".join(krw[i:i + 100])))
    except Exception as e:  # noqa: BLE001
        return {}, {s: "업비트: %s" % str(e)[:100] for s in want}, None
    allq = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("market") and _num(r.get("trade_price")) is not None:
            allq[r["market"]] = _upbit_q(r, names.get(r["market"], ""))
    ranked = sorted(allq.values(), key=lambda q: -(q.get("tv") or 0))
    top = [q["s"] for q in ranked[:CRYPTO_TOP]]
    # 시가총액 = CoinGecko 유통량 × 업비트 원화 가격 (유통량이 없으면 CoinGecko 시가총액)
    mc, mc_at = coin_mcaps()
    for sym_, q in allq.items():
        coin = sym_.split("-", 1)[1]
        m = mc.get(coin)
        if m and coin not in STABLES:
            q["mcap"] = round(m["supply"] * q["p"]) if m.get("supply") else m.get("mcap")
            q["mrank"] = m.get("rank")
    by_mcap = sorted([q for q in allq.values() if q.get("mcap")], key=lambda q: -q["mcap"])
    top_mcap = [q["s"] for q in by_mcap[:CRYPTO_TOP]]
    for s in set(top) | set(top_mcap) | want:
        if s in allq:
            quotes[s] = allq[s]
        elif s in want:
            errors[s] = "업비트 원화 마켓에 없음"
    for s in [c[0] for c in CRYPTO] + [x for x in detail if UPBIT_RE.match(x)]:
        if s in quotes and not quotes[s].get("sp"):
            try:
                _upbit_candles(quotes[s])
            except Exception:  # noqa: BLE001
                pass
    # 김치 프리미엄: 원화 가격 ÷ (USDT 마켓 가격 × 원/달러) − 1
    kimchi = []
    try:
        us = json.loads(curl("https://api.upbit.com/v1/ticker?markets=USDT-BTC,USDT-ETH,USDT-XRP,USDT-SOL"))
        for r in us if isinstance(us, list) else []:
            coin = r["market"].split("-")[1]
            k, usd = allq.get("KRW-" + coin), _num(r.get("trade_price"))
            if k and usd and usdkrw:
                kimchi.append({"s": "KRW-" + coin, "n": names.get("KRW-" + coin, coin), "krw": k["p"], "usd": usd,
                               "prem": round((k["p"] / (usd * usdkrw) - 1) * 100, 2)})
    except Exception:  # noqa: BLE001
        pass
    usdt = allq.get("KRW-USDT")
    if usdt and usdkrw:
        kimchi.append({"s": "KRW-USDT", "n": "테더(USDT)", "krw": usdt["p"], "usd": 1.0, "prem": round((usdt["p"] / usdkrw - 1) * 100, 2)})
    up = sum(1 for q in allq.values() if (q.get("chp") or 0) > 0.05)
    dn = sum(1 for q in allq.values() if (q.get("chp") or 0) < -0.05)
    movers = sorted([q for q in ranked[:100] if q.get("chp") is not None and q["s"].split("-", 1)[1] not in STABLES], key=lambda q: -q["chp"])
    summary = {"top": top, "top_mcap": top_mcap, "mcap_at": mc_at, "mcap_total": sum(q["mcap"] for q in by_mcap), "count": len(allq), "up": up, "down": dn, "flat": len(allq) - up - dn, "usdkrw": usdkrw,
               "gainers": [[q["s"], q["yn"], q["chp"]] for q in movers[:6]],
               "losers": [[q["s"], q["yn"], q["chp"]] for q in movers[::-1][:6]],
               "kimchi": kimchi, "tv_total": sum((q.get("tv") or 0) for q in allq.values())}
    return quotes, errors, summary


# ---------------------------------------------------------------- 한글 이름 검색 목록 (일주일에 한 번)
NAMES_JSON = os.path.join(DATA_DIR, "market-names.json")
NAMES_JS = os.path.join(DATA_DIR, "market-names.js")
MASTER_BASE = "https://new.real.download.dws.co.kr/common/master/"
KR_GROUPS = {"ST", "EF", "EN", "RT", "IF", "DR", "FS", "BC"}


def _zip_text(url):
    import io
    import zipfile
    r = subprocess.run([CURL, "-sSL", "--max-time", "40", url], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("받지 못함: %s" % url.rsplit("/", 1)[-1])
    with zipfile.ZipFile(io.BytesIO(r.stdout)) as z:
        return z.read(z.namelist()[0]).decode("cp949", "ignore")


def build_names(force=False):
    """국내(코스피·코스닥)·미국(나스닥·뉴욕·아멕스)·업비트 원화 마켓의 한글 이름 → 심볼 목록"""
    old = load_json(NAMES_JSON, None)
    if old and not force and time.time() - old.get("_at", 0) < 7 * 86400:
        return old["rows"]
    rows, errs = [], []
    for fname, tail, suffix in (("kospi_code.mst.zip", 227, ".KS"), ("kosdaq_code.mst.zip", 221, ".KQ")):
        try:
            for line in _zip_text(MASTER_BASE + fname).splitlines():
                line = line.rstrip("\r\n")
                if len(line) <= tail + 21:
                    continue
                code, rest = line[0:9].strip(), line[21:]
                name, part2 = rest[:len(rest) - tail].strip(), rest[len(rest) - tail:]
                if re.match(r"^\d{6}$", code) and name and part2[:2] in KR_GROUPS:
                    rows.append([name, code + suffix, "kr", "ETF" if part2[:2] in ("EF", "EN") else ""])
        except Exception as e:  # noqa: BLE001
            errs.append(str(e))
    excd = load_json(kis.EXCD_FILE, {}) or {}
    for ex in ("nas", "nys", "ams"):
        try:
            for line in _zip_text(MASTER_BASE + ex + "mst.cod.zip").splitlines():
                c = line.split("\t")
                if len(c) < 9 or c[8].strip() not in ("2", "3"):
                    continue
                sym, kor, eng = c[4].strip(), c[6].strip(), c[7].strip()
                if not sym or not kor:
                    continue
                ours = sym.replace(".", "-").replace("/", "-")
                rows.append([kor, ours, "us", eng[:40]])
                if ours not in excd:
                    excd[ours] = [c[2].strip() or ex.upper(), sym]
        except Exception as e:  # noqa: BLE001
            errs.append(str(e))
    for m in upbit_markets():
        if m["m"].startswith("KRW-") and m.get("k"):
            rows.append([m["k"], m["m"], "cr", m.get("e", "")])
    if not rows:
        if old:
            return old["rows"]
        raise RuntimeError("이름 목록을 받지 못했어요: " + "; ".join(errs))
    save_json(kis.EXCD_FILE, excd)
    save_json(NAMES_JSON, {"_at": time.time(), "rows": rows, "errors": errs})
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    tmp = NAMES_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.MARKET_NAMES = %s;\n" % payload)
    os.replace(tmp, NAMES_JS)
    log("names %d개 (오류 %d)" % (len(rows), len(errs)))
    return rows


def _nk(s):
    return re.sub(r"[\s·\-_/().,&]", "", str(s or "")).lower()


def find_name(text, market=""):
    """한글(또는 영문) 이름 → (심볼, 시장, 이름). 정확히 같은 이름이 먼저, 그다음 앞부분이 같은 것."""
    try:
        rows = build_names()
    except Exception:  # noqa: BLE001
        return None
    q = _nk(text)
    if not q:
        return None
    exact = [r for r in rows if _nk(r[0]) == q or _nk(r[3]) == q]
    pool = exact or [r for r in rows if _nk(r[0]).startswith(q)]
    if not pool:
        return None
    pool.sort(key=lambda r: (r[2] != market, r[3] == "ETF", len(r[0])))
    r = pool[0]
    return r[1], r[2], r[0]


NEWS_STATE = os.path.join(DATA_DIR, "news-state.json")
NEWS_GAP = 60     # 분류 하나씩, 적어도 1분 간격으로 차례로 받음
WL_CHUNK = 6      # 관심종목 뉴스: 한 번에 이름 6개씩 묶어 검색


def _rss(q, limit=15):
    """Google 뉴스 RSS 검색 한 번 → [{title, source, url, t}]"""
    url = "https://news.google.com/rss/search?q=%s&hl=ko&gl=KR&ceid=KR:ko" % quote(q + " when:1d")
    root = ET.fromstring(curl(url, timeout=12))
    out, seen = [], set()
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None and src_el.text else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        key = re.sub(r"\W+", "", title)[:40]
        if not title or key in seen:
            continue
        seen.add(key)
        t = None
        try:
            t = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST).isoformat()
        except (TypeError, ValueError, IndexError):
            pass
        out.append({"title": title, "source": source, "url": (it.findtext("link") or "").strip(), "t": t})
        if len(out) >= limit:
            break
    return out


NEWS_SUFFIX = re.compile(r"\s*(테크놀로지스?|테크놀러지|테크|홀딩스|코퍼레이션|인코퍼레이티드|인터내셔널|그룹|\(주\)|㈜|Inc\.?|Corp\.?|Corporation|Ltd\.?|Co\.?)\s*$", re.I)


def _watch_terms(watch):
    """관심종목 → [(검색 이름, 심볼, 시장, 제목에서 찾을 이름들)]. 한글 이름을 기사에 흔히 쓰는 짧은 꼴로
    (마이크론 테크놀로지 → 마이크론, 엑스알피(리플) → 리플·엑스알피·XRP, 영문 ETF 긴 이름 → 티커)"""
    try:
        kname = dict((r[1], r[0]) for r in build_names())
    except Exception:  # noqa: BLE001
        kname = {}
    out, seen = [], set()
    for mk in ("kr", "us", "cr"):
        for x in watch.get(mk, []):
            sym = x["symbol"]
            nm = (kname.get(sym) or x.get("name") or "").strip()
            names = []
            m = re.match(r"^(.+?)\s*\((.+)\)\s*$", nm)
            if m:
                names += [m.group(2).strip(), m.group(1).strip()]
            else:
                names.append(nm)
            short = []
            for n in names:
                prev = None
                while n and n != prev:
                    prev, n = n, NEWS_SUFFIX.sub("", n).strip()
                if n:
                    short.append(n)
            tick = sym.split("-")[-1] if mk == "cr" else sym if mk == "us" else ""
            if mk == "us" and (not short or re.match(r"^[A-Z0-9 .&-]{12,}$", short[0])):  # 영문 긴 이름(ETF 등)은 티커로
                short = [sym]
            elif tick and len(tick) >= 3:
                short.append(tick)
            short = [n for n in dict.fromkeys(short) if len(n) >= 2]
            if short and short[0] not in seen:
                seen.add(short[0])
                out.append((short[0], sym, mk, short))
    return out


def _news_fallback(old_news, cat, mk=None):
    """못 받은 분류: 지난 기사(없으면 market.db 최근 기사)를 '지난 기사'로"""
    keep = [dict(x, stale=True) for x in old_news if x.get("cat") == cat]
    if keep:
        return keep
    try:
        c = marketdb.connect()
        try:
            return [dict(x, stale=True) for x in marketdb.recent_news(c, cat, 15)]
        finally:
            c.close()
    except Exception:  # noqa: BLE001
        return []


def news_step(old, watch):
    """뉴스는 한 번에 한 분류만, 차례로 받는다 (국내 → 해외 → 금리·원자재 → 가상자산 → 관심종목 …).
    분류마다 NEWS_SEC(기본 30분)마다 새로 받고, 못 받은 분류는 지난 기사를 두고 5분 뒤 다시.
    관심종목은 이름 6개씩 묶어 검색해서, 30분 안에 전체가 한 바퀴 돌도록 더 자주 차례가 온다.
    반환: (기사 목록, 오류 목록, 마지막으로 받은 시각)"""
    st = load_json(NEWS_STATE, {}) or {}
    at, err = st.get("at") or {}, st.get("err") or {}
    news = list(old.get("news") or [])
    terms = _watch_terms(watch)
    chunks = max(1, (len(terms) + WL_CHUNK - 1) // WL_CHUNK)
    every = dict((c, NEWS_SEC) for c, _ in NEWS_QUERIES)
    if terms:
        if st.get("wl_n") != len(terms):  # 관심종목이 바뀌면 한 바퀴는 1분 간격으로 빨리 돎
            st["wl_n"], st["wl_full"] = len(terms), False
        every["wl"] = NEWS_SEC / chunks if st.get("wl_full") else NEWS_GAP
    now = time.time()
    due = [c for c in every if now - at.get(c, 0) >= (NEWS_RETRY_SEC if c in err else every[c])]
    if due and now - st.get("last", 0) >= NEWS_GAP:
        cat = min(due, key=lambda c: at.get(c, 0))
        st["last"] = at[cat] = now
        try:
            if cat == "wl":
                cur = int(st.get("wl_cursor") or 0) % len(terms)
                part = terms[cur:cur + WL_CHUNK]
                if cur + WL_CHUNK >= len(terms):  # 한 바퀴 끝 → 처음부터
                    st["wl_cursor"], st["wl_full"] = 0, True
                else:
                    st["wl_cursor"] = cur + WL_CHUNK
                got = []
                for x in _rss(" OR ".join('"%s"' % t[0] for t in part), 30):
                    tl = x["title"].replace(" ", "").lower()
                    hit = next((t for t in part if any(a.replace(" ", "").lower() in tl for a in t[3])), None)
                    if hit:  # 제목에 이름이 있는 기사만
                        got.append(dict(x, cat="wl", nm=hit[0], sym=hit[1], mk=hit[2]))
                done = set(t[1] for t in part)
                alive = set(t[1] for t in terms)
                cut = (now_kst() - timedelta(days=3)).isoformat()
                rest = [x for x in news if x.get("cat") == "wl" and x.get("sym") in alive and x.get("sym") not in done and (x.get("t") or "") >= cut]
                news = [x for x in news if x.get("cat") != "wl"] + sorted(rest + got, key=lambda x: x.get("t") or "", reverse=True)[:60]
            else:
                q = dict(NEWS_QUERIES)[cat]
                got = [dict(x, cat=cat) for x in _rss(q, 15)]
                news = [x for x in news if x.get("cat") != cat] + got
            err.pop(cat, None)
            if got:
                try:
                    c = marketdb.connect()
                    try:
                        marketdb.save_news(c, got)
                    finally:
                        c.close()
                except Exception as e:  # noqa: BLE001
                    log("뉴스 저장 실패: %s" % e)
        except Exception as e:  # noqa: BLE001
            err[cat] = str(e)[:100]
            if cat != "wl":
                news = [x for x in news if x.get("cat") != cat] + _news_fallback(old.get("news") or [], cat)
            else:
                news = [x if x.get("cat") != "wl" else dict(x, stale=True) for x in news]
        st["at"], st["err"] = at, err
        save_json(NEWS_STATE, st)
    news.sort(key=lambda x: x.get("t") or "", reverse=True)
    names = {"wl": "관심종목"}
    return news, ["%s: %s" % (c, e) for c, e in err.items() if c in every or c in names], max(at.values()) if at else None


# ---------------------------------------------------------------- 브리핑 (최근 시황 인포그래픽)
def _js_array(js, name):
    """`const name=[ ... ];`의 배열 원문을 (문자열 안의 괄호는 건너뛰며) 잘라낸다."""
    m = re.search(r"const\s+%s\s*=\s*\[" % re.escape(name), js)
    if not m:
        return None
    i, depth, in_str, esc = m.end() - 1, 0, None, False
    start = i
    while i < len(js):
        c = js[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == in_str:
                in_str = None
        elif c in "\"'`":
            in_str = c
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return js[start:i + 1]
        i += 1
    return None


def _strip(s):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or ""))).strip()


def read_brief():
    try:
        files = sorted(f for f in os.listdir(INFOGRAPHIC_DIR) if re.match(r"^\d{4}-\d{2}-\d{2}\.html$", f))
    except OSError:
        return None
    if not files:
        return None
    name = files[-1]
    try:
        with open(os.path.join(INFOGRAPHIC_DIR, name), encoding="utf-8", errors="ignore") as f:
            doc = f.read()
    except OSError:
        return None
    out = {"date": name[:10], "file": "infographics/" + name, "headline": "", "lede": "", "cards": [], "watch": [], "sources": []}
    m = re.search(r"<h1[^>]*>(.*?)</h1>", doc, re.S | re.I)
    if m:
        out["headline"] = _strip(m.group(1))
    m = re.search(r'<p[^>]*class="lede"[^>]*>(.*?)</p>', doc, re.S | re.I)
    if m:
        out["lede"] = _strip(m.group(1))
    js = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", doc, re.S | re.I))
    cards = _js_array(js, "cards")
    if cards:
        for block in re.findall(r"\{([^{}]*)\}", cards):
            card = {}
            for k, v in re.findall(r'(\w+)\s*:\s*"((?:[^"\\]|\\.)*)"', block):
                try:
                    card[k] = json.loads('"' + v + '"')
                except ValueError:
                    card[k] = v
            if card.get("h"):
                out["cards"].append({k: card.get(k, "") for k in ("tag", "stat", "dir", "h", "p")})
    for key, dest in (("watch", "watch"), ("src", "sources")):
        arr = _js_array(js, key)
        if arr:
            try:
                out[dest] = [x for x in json.loads(arr) if isinstance(x, list) and len(x) >= 2][:12]
            except ValueError:
                pass
    return out


# ---------------------------------------------------------------- 한국 금리 (한국은행 ECOS, 선택)
def ecos_key():
    s = load_json(SETTINGS, {}) or {}
    return (os.environ.get("ECOS_API_KEY") or s.get("ecos_api_key") or "").strip()


def fetch_kr_rates():
    key = ecos_key()
    if not key:
        return {"ok": False, "need_key": True, "items": []}
    cache = load_json(ECOS_CACHE, None)
    if cache and time.time() - cache.get("_at", 0) < 3600:
        return cache
    end = now_kst()
    start = end - timedelta(days=20)
    items, errs = [], []
    for code, name in ECOS_ITEMS:
        url = "https://ecos.bok.or.kr/api/StatisticSearch/%s/json/kr/1/40/817Y002/D/%s/%s/%s" % (
            quote(key, safe=""), start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), code)
        try:
            j = json.loads(curl(url, timeout=12))
            rows = (j.get("StatisticSearch") or {}).get("row") or []
            rows = [r for r in rows if _num(r.get("DATA_VALUE")) is not None]
            if not rows:
                msg = (j.get("RESULT") or {}).get("MESSAGE") or "자료 없음"
                raise RuntimeError(msg)
            last, prev = rows[-1], rows[-2] if len(rows) > 1 else None
            v = _num(last["DATA_VALUE"], 3)
            pv = _num(prev["DATA_VALUE"], 3) if prev else None
            d = last.get("TIME", "")
            items.append({"n": name, "v": v, "pv": pv, "bp": round((v - pv) * 100, 1) if pv is not None else None,
                          "d": "%s-%s-%s" % (d[:4], d[4:6], d[6:8]) if len(d) == 8 else d,
                          "sp": [_num(r["DATA_VALUE"], 3) for r in rows[-15:]]})
        except Exception as e:  # noqa: BLE001
            errs.append("%s: %s" % (name, str(e)[:100]))
    res = {"ok": bool(items), "items": items, "errors": errs, "_at": time.time()}
    if items:
        save_json(ECOS_CACHE, res)
    return res


# ---------------------------------------------------------------- 관심종목
def load_watch():
    w = load_json(WATCHLIST, None)
    if not isinstance(w, dict):
        w = json.loads(json.dumps(DEFAULT_WATCH))
        save_watch(w)
    moved = False
    for k in ("kr", "us", "fx", "cr"):
        lst = w.get(k)
        w[k] = [x for x in lst if isinstance(x, dict) and SYMBOL_RE.match(str(x.get("symbol", "")))] if isinstance(lst, list) else []
        for x in w[k]:
            if x["symbol"] in CRYPTO_MIGRATE:  # 코인은 업비트 원화 시세로
                x["symbol"] = CRYPTO_MIGRATE[x["symbol"]]
                moved = True
    # 코인은 '가상자산' 관심종목(cr)으로 옮김
    if "cr" not in (load_json(WATCHLIST, {}) or {}):
        coins = [x for x in w["fx"] if UPBIT_RE.match(x["symbol"])]
        w["fx"] = [x for x in w["fx"] if not UPBIT_RE.match(x["symbol"])]
        have = set(c["symbol"] for c in coins)
        w["cr"] = coins + [x for x in DEFAULT_WATCH["cr"] if x["symbol"] not in have]
        moved = True
    if moved:
        save_watch(w)
    return w


def save_watch(w):
    data = {"_설명": "투자 탭 관심종목. kr=국내, us=해외, fx=채권·원자재·환율·코인. kr=국내, us=해외, fx=채권·원자재·환율, cr=가상자산(업비트 원화). symbol 예: 005930.KS, 247540.KQ, NVDA, GC=F, KRW=X, KRW-BTC. 화면에서는 한글 이름으로 찾아 넣을 수 있어요.",
            "kr": w.get("kr", []), "us": w.get("us", []), "fx": w.get("fx", []), "cr": w.get("cr", [])}
    save_json(WATCHLIST, data)


def config(watch):
    return {"futures_kr": kisfut.SYMBOLS, "eco_stocks": ECO_STOCKS, "indices_kr": INDICES_KR, "indices_us": INDICES_US, "indices_global": INDICES_GLOBAL, "rates_us": RATES_US, "rates_other": RATES_OTHER,
            "fx": FX, "cmdty": CMDTY, "crypto": CRYPTO, "bond_etf": BOND_ETF, "basket_kr": BASKET_KR, "basket_us": BASKET_US,
            "watch": {k: watch.get(k, []) for k in ("kr", "us", "fx", "cr")}}


def all_symbols(watch):
    syms = []
    for lst in (INDICES_KR, INDICES_US, INDICES_GLOBAL, RATES_US, RATES_OTHER, FX, CMDTY, CRYPTO, BOND_ETF, BASKET_KR, BASKET_US, ECO_STOCKS):
        syms += [x[0] for x in lst]
    for k in ("kr", "us", "fx", "cr"):
        syms += [x["symbol"] for x in watch.get(k, [])]
    seen, out = set(), []
    for s in syms:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---------------------------------------------------------------- 저장
def write_out(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    save_json(CACHE, data)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.MARKET = %s;\n" % payload)
    os.replace(tmp, OUT_JS)


US_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def put_morning():
    """방금 만든 내 종목 브리핑을 화면용 자료에 넣는다 (시세는 그대로)"""
    with Lock():
        data = load_json(CACHE, None)
        if data:
            data["morning"] = morning.view()
            write_out(data)


def kis_fetch(k, syms, watch):
    """한투로 받을 수 있는 것을 모두 받는다. (시세, 시장 전체 상승·하락 수, 한국 금리, 오류, 해석한 코드)"""
    kr_idx = [s for s in syms if s in kis.KR_INDEX]
    kr_stk = [s for s in syms if re.match(r"^\d{6}\.(KS|KQ)$", s)]
    not_stock = kis.OVERSEAS_IDS | kis.DERIVED_IDS | NO_YAHOO | set(x[0] for x in FX + CRYPTO)
    us = [s for s in syms if US_RE.match(s) and s not in not_stock and not s.startswith("^") and "=" not in s and not UPBIT_RE.match(s)]
    detail_us = set(x["symbol"] for x in watch.get("us", []) + watch.get("fx", []))
    detail_kr = [x["symbol"] for x in watch.get("kr", [])] + [x["symbol"] for x in watch.get("fx", []) if re.match(r"^\d{6}\.", x["symbol"])]
    quotes, errors, breadth = {}, {}, {}
    codes = {}

    def do_kr():
        q1, br, e1 = kis.kr_indices(k, kr_idx)
        q2, e2, _ = kis.kr_stocks(k, kr_stk)
        for s in detail_kr:
            if s in q2:
                kis.kr_detail(k, s, q2[s])
        kis.kr_h52(k, ECO_KR_H52, q2)
        e1.update(e2)
        q1.update(q2)
        return q1, br, e1

    def do_us():
        return kis.us_stocks(k, us, detail_us)

    def do_ov():
        try:
            rows = kis.load_master()
        except Exception as e:  # noqa: BLE001
            return {}, {"_master": str(e)[:140]}, {}
        cs = kis.resolve_codes(rows)
        extra = [s for s in cs if s.startswith("_") or s in kis.KR_RATE_NAMES]  # 계산용 환율, 한국 금리
        want = [s for s in syms if s in cs] + extra
        q, e = kis.overseas(k, cs, want)
        return q, e, cs

    with ThreadPoolExecutor(max_workers=3) as ex:
        fk, fu, fo = ex.submit(do_kr), ex.submit(do_us), ex.submit(do_ov)
        q, breadth, e = fk.result()
        quotes.update(q); errors.update(e)
        q, e = fu.result()
        quotes.update(q); errors.update(e)
        q, e, codes = fo.result()
        quotes.update(q); errors.update(e)
    quotes.update(kis.derive_fx(quotes))
    rates = kis.kr_rates_from(quotes)
    for s in list(quotes):
        if s.startswith("_") or s in kis.KR_RATE_NAMES:
            quotes.pop(s, None)
    return quotes, breadth, rates, errors, codes


def update_oi(k, force=False):
    """선물 미결제약정: 국내는 장중 5분마다 쌓고, CFTC(미국)는 12시간마다. 반환: 이번에 부른 수"""
    n = 0
    c = marketdb.connect()
    try:
        if force or marketdb.kr_due(c):
            items = kis.kr_futures_oi(k)
            n += len(kis.KR_FUT)
            prev = {}
            for it in items:
                code = (it.get("front") or {}).get("code")
                if code:
                    try:
                        oi, d = kis.front_oi_change(k, code)
                        n += 1
                        if oi is not None and d is not None:
                            prev[it["id"]] = (oi - d, code)
                    except Exception:  # noqa: BLE001
                        pass
            if any(not it.get("error") for it in items):
                marketdb.save_kr(c, items, prev)
            else:
                log("국내 미결제 실패: %s" % "; ".join("%s %s" % (it["id"], it.get("error")) for it in items))
        if force or marketdb.cot_due(c):
            errs = []
            for prod, _nm, _mk in kis.COT_PRODS:
                try:
                    marketdb.save_cot(c, prod, kis.cot_history(k, prod))
                except Exception as e:  # noqa: BLE001
                    errs.append("%s: %s" % (prod, str(e)[:80]))
                n += 1
            marketdb.mark_cot(c, "; ".join(errs[:3]) + (" 외 %d" % (len(errs) - 3) if len(errs) > 3 else "") if errs else "")
    finally:
        c.close()
    return n


def oi_view():
    try:
        c = marketdb.connect()
        try:
            return marketdb.build(c, [(p, nm) for p, _cls, nm in kis.KR_FUT], kis.COT_PRODS)
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        return {"kr": [], "cot": [], "error": str(e)[:160]}


def signals_view(watch):
    """관심종목 매매 신호 (모아 둔 일봉으로 계산만). 관리 탭에서 껐거나 문제가 있으면 None"""
    if not common.settings()["trade_signals"]:
        return None
    try:
        return tradesig.view(tradesig.targets(watch))
    except Exception as e:  # noqa: BLE001
        log("매매 신호 실패: %s" % e)
        return None


def view_bars():
    """'신호' 화면용 지수·선물 일봉 (장이 끝날 때마다 한 번). 새로 받은 것이 있으면 True"""
    key, secret, _ = kis.credentials() if SRC["kis"] else ("", "", "")
    if not key:
        return False
    try:
        n, bad = viewsig.fill(kis.Kis(key, secret))
        if n or bad:
            log("지수 일봉 %d개%s" % (n, " · 실패 " + "; ".join("%s %s" % x for x in list(bad.items())[:5]) if bad else ""))
        return n > 0
    except Exception as e:  # noqa: BLE001
        log("지수 일봉 실패: %s" % e)
        return False


def daily_fill():
    """앱을 켜지 않은 날에도 신호를 계산할 수 있게 지수 일봉과 지수 수급만 받는다 (briefing.py가 부름)"""
    apply_settings()
    view_bars()
    key, secret, _ = kis.credentials() if SRC["kis"] else ("", "", "")
    if key:
        flow.fill(kis.Kis(key, secret), [])


def views_view(watch):
    """'신호' 화면: 국외·국내·종목의 롱·숏·관망 판단 (모아 둔 일봉으로 계산만). 문제가 있으면 None"""
    try:
        used = {}
        out = viewsig.view(watch, None, used)
    except Exception as e:  # noqa: BLE001
        log("신호 판단 실패: %s" % e)
        return None
    try:
        out["charts"] = viewproof.write(used)  # 판단에 쓴 일봉으로 그린 차트 자료 (data/view-charts.js)
    except Exception as e:  # noqa: BLE001
        log("신호 차트 실패: %s" % e)
    return out


def flow_view(watch):
    """외국인·기관 수급 (모아 둔 것만). 문제가 있으면 None"""
    try:
        return flow.view([x["symbol"] for x in watch.get("kr", [])])
    except Exception as e:  # noqa: BLE001
        log("수급 실패: %s" % e)
        return None


def refresh(watch=None):
    cfg = apply_settings()
    watch = watch or load_watch()
    old = load_json(CACHE, None) or {}
    t0 = time.time()
    syms = all_symbols(watch)
    quotes, errors, breadth = {}, {}, {}
    key, secret, frm = kis.credentials() if SRC["kis"] else ("", "", "")
    kinfo = {"on": bool(key), "off": not SRC["kis"], "from": frm, "error": "", "errors": {}, "calls": 0, "count": 0}
    kis_rates = []
    if key:
        k = kis.Kis(key, secret)
        try:
            k.access_token()
            kq, breadth, kis_rates, kerr, _codes = kis_fetch(k, syms, watch)
            quotes.update(kq)
            kinfo["errors"] = kerr
            kinfo["count"] = len(kq)
            try:  # 함께 온 나스닥 선물 1분봉을 모아 둔다 ('신호' 차트의 30분·1시간 봉)
                intraday.keep(kis.MINUTES)
            except Exception as e:  # noqa: BLE001
                log("분봉 저장 실패: %s" % e)
        except Exception as e:  # noqa: BLE001
            kinfo["error"] = str(e)[:200]
        if not kinfo["error"]:
            try:  # 국내 지수선물(주간·야간)
                fq_, fe_ = kisfut.quotes(k)
                quotes.update(fq_)
                kinfo["errors"].update(fe_)
                if fe_:
                    log("국내 선물 실패: %s" % "; ".join("%s %s" % x for x in fe_.items()))
            except Exception as e:  # noqa: BLE001
                log("국내 선물 실패: %s" % e)
            try:
                update_oi(k)
            except Exception as e:  # noqa: BLE001
                log("미결제약정 실패: %s" % e)
        kinfo["calls"] = k.calls
    ust_err = {}
    try:  # 美 2년·5년: 미국 재무부 일별 금리
        tq, ust_err = ustreasury.quotes(curl)
        quotes.update(tq)
    except Exception as e:  # noqa: BLE001
        ust_err = {s: "미국 재무부: %s" % str(e)[:100] for s in ustreasury.WANT}
    try:
        build_names()
    except Exception as e:  # noqa: BLE001
        log("names 실패: %s" % e)
    detail = set(x["symbol"] for k_ in ("kr", "us", "fx", "cr") for x in watch.get(k_, []))
    up_syms = [s for s in syms if UPBIT_RE.match(s)]
    rest = [s for s in syms if s not in quotes and s not in up_syms and s not in NO_YAHOO]
    # Yahoo: 3분마다만, 429면 15분 쉼. 그 사이엔 지난 값을 그대로 씀
    ys = load_json(YAHOO_STATE, {}) or {}
    oldq = old.get("quotes") or {}
    yahoo_due = SRC["yahoo"] and rest and time.time() - ys.get("at", 0) >= YAHOO_SEC and time.time() >= ys.get("pause_until", 0)
    with ThreadPoolExecutor(max_workers=4) as ex:
        fq = ex.submit(fetch_quotes, rest) if yahoo_due else None
        fu = ex.submit(fetch_upbit, up_syms, detail, (quotes.get("KRW=X") or {}).get("p")) if SRC["upbit"] else None
        fn = ex.submit(news_step, old, watch)
        fr = ex.submit(fetch_kr_rates) if not kis_rates else None
        if fq:
            yq, errors = fq.result()
            n429 = sum(1 for e in errors.values() if "429" in str(e))
            ys = {"at": time.time(), "pause_until": time.time() + YAHOO_PAUSE if n429 and n429 >= len(rest) / 2 else 0,
                  "last_error": "HTTP 429" if n429 else ""}
            save_json(YAHOO_STATE, ys)
        else:
            yq, errors = {}, {}
            for s in rest:  # 이번엔 Yahoo를 부르지 않음 → 지난 값
                if s in oldq and oldq[s].get("src") == "yahoo":
                    yq[s] = oldq[s]
                else:
                    errors[s] = ("Yahoo 꺼짐(관리 탭)" if not SRC["yahoo"] else "Yahoo 쉬는 중(429 뒤)" if time.time() < ys.get("pause_until", 0)
                                 else "Yahoo 다음 차례")
        for q in yq.values():
            q["src"] = "yahoo"
        quotes.update(yq)
        uq, ue, crypto = fu.result() if fu else ({}, {s: "업비트 꺼짐(관리 탭)" for s in up_syms}, None)
        quotes.update(uq)
        errors.update(ue)
        try:
            news, news_err, news_at = fn.result()
        except Exception as e:  # noqa: BLE001
            log("뉴스 실패: %s" % e)
            news, news_err, news_at = old.get("news") or [], old.get("news_errors") or [], old.get("news_at")
        kr_rates = fr.result() if fr else {"ok": True, "src": "kis", "items": kis_rates}
    for s in NO_YAHOO:  # 한투에서 못 받은 한투 전용 항목
        if s in syms and s not in quotes:
            errors[s] = ust_err.get(s) or (kinfo["errors"] or {}).get(s) or ("한투 키 없음" if not key else "한투에서 받지 못함")
    # 이번에 못 받은 종목은 지난 값을 남겨 두고 '지난 값'으로 표시
    for s in errors:
        oq = (old.get("quotes") or {}).get(s)
        if oq:
            oq = dict(oq)
            oq["stale"] = True
            oq.setdefault("stale_since", old.get("fetched_at") or time.time())
            if time.time() - oq["stale_since"] < STALE_MAX:  # 하루 넘게 못 받은 값은 보여 주지 않음
                quotes[s] = oq
    if not news and old.get("news"):
        news = old["news"]
    data = {
        "updated_at": now_kst().isoformat(timespec="seconds"), "fetched_at": time.time(), "took": round(time.time() - t0, 1),
        "ok": len(quotes) > 0, "quotes": quotes, "errors": errors, "news": news, "news_errors": news_err, "news_at": news_at,
        "yahoo": {"pause_until": ys.get("pause_until", 0), "last_error": ys.get("last_error", "")},
        "crypto": crypto or (old.get("crypto") if SRC["upbit"] else None),
        "settings": {"period_sec": cfg["market_period_sec"], "background": cfg["market_background"], "sources": dict(SRC), "news_sec": NEWS_SEC},
        "brief": read_brief(), "kr_rates": kr_rates, "oi": oi_view(), "signals": signals_view(watch), "views": views_view(watch), "flow": flow_view(watch), "morning": morning.view(), "config": config(watch), "kis": kinfo, "kr_breadth": breadth,
        "source": ("한국투자증권 Open API" + (" + Yahoo" if any(q.get("src") == "yahoo" for q in quotes.values()) else "") if kinfo["count"]
                   else "Yahoo Finance(지연 시세 포함)") + " · 업비트 · Google 뉴스",
    }
    if not quotes and old.get("quotes"):
        data["quotes"] = old["quotes"]
        data["ok"] = False
        data["error"] = "시세를 하나도 받지 못했어요 (인터넷 연결 확인) · 지난 값을 보여 줘요"
    write_out(data)
    try:  # 한 달 차트용 일봉을 조금씩 DB에
        bk = kis.Kis(key, secret) if key and not kinfo["error"] else None
        n_, bad_ = bars.fill(lambda s: _upbit_chart(s, "1m")[0] if UPBIT_RE.match(s) else _kis_chart(bk, s, "1m")[0],
                             [s for s in sorted(quotes, key=lambda s: s not in detail and s not in syms) if (SRC["upbit"] if UPBIT_RE.match(s) else bk)])
        if n_ or bad_:
            log("일봉 %d종목 저장%s" % (n_, " · 실패 " + "; ".join("%s %s" % x for x in list(bad_.items())[:5]) if bad_ else ""))
    except Exception as e:  # noqa: BLE001
        log("일봉 실패: %s" % e)
    if cfg["trade_signals"]:
        try:  # 매매 신호용 일봉 (장중 30분마다)
            sk = kis.Kis(key, secret) if key and not kinfo["error"] else None
            src = (sk, curl, load_json(kis.EXCD_FILE, {}) or {}, [s for s in tradesig.targets(watch) if SRC["upbit"] or not UPBIT_RE.match(s)])
            n_, bad_ = tradesig.fill(*src)
            if n_ or bad_:
                log("신호용 일봉 %d종목%s" % (n_, " · 실패 " + "; ".join("%s %s" % x for x in list(bad_.items())[:5]) if bad_ else ""))
            h_, hbad_ = tradesig.backfill(*src)  # 신호 성적표용 옛 일봉 (다 모으면 할 일 없음)
            if h_ or hbad_:
                log("성적표용 옛 일봉 %d개%s" % (h_, " · 실패 " + "; ".join("%s %s" % x for x in list(hbad_.items())[:5]) if hbad_ else ""))
            if n_ or bad_ or h_:
                data["signals"] = signals_view(watch)
                write_out(data)
        except Exception as e:  # noqa: BLE001
            log("신호용 일봉 실패: %s" % e)
    if key and not kinfo["error"] and view_bars():
        data["views"] = views_view(watch)
        write_out(data)
    if key and not kinfo["error"]:
        try:  # 외국인·기관 수급 (평일 장이 끝난 뒤 두 번)
            n_, bad_ = flow.fill(kis.Kis(key, secret), [x["symbol"] for x in watch.get("kr", [])])
            if n_ or bad_:
                log("수급 %d종목%s" % (n_, " · 실패 " + "; ".join("%s %s" % x for x in list(bad_.items())[:5]) if bad_ else ""))
                data["flow"] = flow_view(watch)
                write_out(data)
        except Exception as e:  # noqa: BLE001
            log("수급 실패: %s" % e)
    if data["ok"]:
        try:  # 가격 알림·새 매매 신호 알림
            for line in pricealert.check(data["quotes"], watch, FX_UNIT, data["signals"]):
                log("알림: " + line)
        except Exception as e:  # noqa: BLE001
            log("알림 실패: %s" % e)
    log("refresh %d/%d종목(한투 %d·업비트 %d·야후 %d%s, 한투 호출 %d) %.1f초 실패 %d · 뉴스 %d%s" % (
        len(quotes) - sum(1 for q in quotes.values() if q.get("stale")), len(syms), kinfo["count"], len(uq), len(yq),
        "" if fq else "(지난 값)", kinfo["calls"],
        data["took"], len(errors), len(news), (" · 한투 오류: " + kinfo["error"]) if kinfo["error"] else ""))
    return data


def alert_check(online=lambda: True):
    """앱이 꺼져 있을 때의 가격 알림: 알림을 건 종목의 시세만 받아 확인한다 (30분마다 예약 실행).

    받은 시세는 일부뿐이라 화면용 시세 파일에는 쓰지 않는다. 할 일이 없으면 "", 했으면 기록할 한 줄을 돌려준다.
    """
    apply_settings()
    if not pricealert.armed(load_watch()) or not online():
        return ""
    with Lock():
        watch = load_watch()
        syms = pricealert.armed(watch)
        if not syms or time.time() - (load_json(CACHE, {}) or {}).get("fetched_at", 0) < ALERT_SKIP_SEC:
            return ""  # 앱이 방금 시세를 받으며 확인했음
        quotes, bad = {}, []
        coins = [s for s in syms if UPBIT_RE.match(s)]
        if coins and SRC["upbit"]:
            try:
                for r in json.loads(curl("https://api.upbit.com/v1/ticker?markets=" + ",".join(coins))):
                    quotes[r["market"]] = _upbit_q(r, "")
            except Exception as e:  # noqa: BLE001
                bad.append("업비트 %s" % str(e)[:80])
        rest = [s for s in syms if s not in coins]
        key, secret, _ = kis.credentials() if SRC["kis"] else ("", "", "")
        if rest and key:
            try:
                k = kis.Kis(key, secret)
                k.access_token()
                base = [x[0] for x in FX] if set(rest) & kis.DERIVED_IDS else []  # 원/엔·달러인덱스 등은 다른 환율로 계산
                quotes.update(kis_fetch(k, list(dict.fromkeys(rest + base)), {})[0])
            except Exception as e:  # noqa: BLE001
                bad.append("한투 %s" % str(e)[:80])
        rest = [s for s in rest if s not in quotes and s not in NO_YAHOO]
        ys = load_json(YAHOO_STATE, {}) or {}
        if rest and SRC["yahoo"] and time.time() >= max(ys.get("pause_until", 0), ys.get("at", 0) + YAHOO_SEC):
            quotes.update(fetch_quotes(rest)[0])
        sent = pricealert.check(quotes, watch, FX_UNIT)
        for line in sent:
            log("알림: " + line)
        miss = [s for s in syms if s not in quotes]
        if miss:
            bad.append("못 받은 종목 " + ", ".join(miss[:5]))
        line = "가격 알림 확인 %d종목 · 알림 %d건%s" % (len(syms) - len(miss), len(sent), " · " + "; ".join(bad) if bad else "")
        log(line)
        return line


def normalize(market, symbol):
    s = symbol.strip().upper().replace(" ", "")
    if market == "kr" and re.match(r"^\d{6}$", s):
        return [s + ".KS", s + ".KQ"]
    if re.match(r"^\d{6}$", s):
        return [s + ".KS", s + ".KQ"]
    return [s]


def watch_add(market, symbol, name=""):
    raw = (symbol + " " + (name or "")).strip()
    if re.search(r"[^\x00-\x7f]", symbol or ""):  # 한글 이름으로 넣은 경우
        hit = find_name(raw, market) or find_name(symbol, market)
        if not hit:
            raise ValueError("'%s'(이)라는 종목을 찾지 못했어요" % raw)
        symbol, market, name = hit[0], hit[1], name if re.search(r"[^\x00-\x7f]", name or "") and name != symbol else hit[2]
    if market not in ("kr", "us", "fx", "cr"):
        raise ValueError("market은 kr / us / fx / cr 중 하나예요")
    cands = [c for c in normalize(market, symbol) if SYMBOL_RE.match(c)]
    if not cands:
        raise ValueError("종목코드·티커를 확인해 주세요")
    watch = load_watch()
    q, last = None, None
    key, secret, _ = kis.credentials()
    if UPBIT_RE.match(cands[0]):
        got, _, _ = fetch_upbit([cands[0]], {cands[0]})
        q = got.get(cands[0])
        if not q:
            raise ValueError("업비트 원화 마켓에 '%s'가 없어요 (예: KRW-BTC)" % cands[0])
        key = ""
    if key:
        try:
            k = kis.Kis(key, secret)
            if re.match(r"^\d{6}\.(KS|KQ)$", cands[0]):
                got, _, _ = kis.kr_stocks(k, [cands[0]])
                if got:
                    q = got[cands[0]]
                    if "코스닥" in (q.get("ex") or "") or "KOSDAQ" in (q.get("ex") or "").upper():
                        q["s"] = cands[0][:6] + ".KQ"
                    else:
                        q["s"] = cands[0][:6] + ".KS"
                    kis.kr_detail(k, q["s"], q)
            elif US_RE.match(cands[0]) and not cands[0].endswith("=X") and "=" not in cands[0]:
                got, _ = kis.us_stocks(k, [cands[0]], {cands[0]})
                q = got.get(cands[0])
        except Exception as e:  # noqa: BLE001
            last = e
    for c in ([] if q else cands):
        try:
            q = fetch_quote(c)
            q["src"] = "yahoo"
            break
        except Exception as e:  # noqa: BLE001
            last = e
    if not q:
        raise ValueError("'%s' 시세를 찾지 못했어요 (%s)" % (symbol, str(last)[:80]))
    sym = q["s"]
    if any(x["symbol"] == sym for x in watch[market]):
        raise ValueError("이미 관심종목에 있어요")
    watch[market].append({"symbol": sym, "name": (name or "").strip()[:30] or q.get("yn") or sym})
    added = {"market": market, "symbol": sym, "name": watch[market][-1]["name"]}
    q["s"] = sym
    save_watch(watch)
    data = load_json(CACHE, None)
    if not data:
        data = refresh(watch)
    else:
        data.setdefault("quotes", {})[sym] = q
        data["config"] = config(watch)
        write_out(data)
    data["_added"] = added  # 화면에 '어느 관심종목에 넣었는지' 알려 주기 (파일에는 안 씀)
    return data


def watch_remove(market, symbol):
    watch = load_watch()
    before = len(watch.get(market, []))
    watch[market] = [x for x in watch.get(market, []) if x["symbol"] != symbol]
    if len(watch[market]) == before:
        raise ValueError("관심종목에 없어요")
    save_watch(watch)
    data = load_json(CACHE, None) or refresh(watch)
    data["config"] = config(watch)
    write_out(data)
    return data


# ---------------------------------------------------------------- 기간 차트 (상세 창 1일 캔들·1주·1달, 누를 때만)
# 점 = [epoch, 시가, 고가, 저가, 종가]
CHART_CACHE = os.path.join(DATA_DIR, "chart-cache.json")
CHART_TTL = {"1d": 60, "1w": 300, "1m": 3600}
KIND_OF = {"1d": "5m", "1w": "30m", "1m": "1d"}


def _yahoo_chart(sym, rng):
    ra, iv = {"1d": ("1d", "5m"), "1w": ("5d", "30m"), "1m": ("1mo", "1d")}[rng]
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=%s" % (quote(sym, safe=""), ra, iv)
    r = (json.loads(curl(url)).get("chart") or {}).get("result") or []
    if not r:
        raise RuntimeError("Yahoo 차트 없음")
    ts = r[0].get("timestamp") or []
    qd = (((r[0].get("indicators") or {}).get("quote") or [{}])[0] or {})
    cl = qd.get("close") or []
    scale = 0.1 if sym in YIELD_SYMBOLS and cl and (cl[-1] or 0) > 20 else 1
    col = lambda n, i: (qd.get(n) or [None] * len(ts))[i] if i < len(qd.get(n) or []) else None  # noqa: E731
    out = []
    for i, t in enumerate(ts):
        b = kis._bar(t, *[(None if col(n, i) is None else col(n, i) * scale) for n in ("open", "high", "low", "close")])
        if b:
            out.append(b)
    return out, iv, "yahoo"


def _upbit_chart(sym, rng):
    if rng == "1d":
        url = "https://api.upbit.com/v1/candles/minutes/5?market=%s&count=200" % sym
    elif rng == "1w":
        url = "https://api.upbit.com/v1/candles/minutes/60?market=%s&count=168" % sym
    else:
        url = "https://api.upbit.com/v1/candles/days?market=%s&count=31" % sym
    out = []
    for c in json.loads(curl(url)):
        try:
            t = int(datetime.strptime(c["candle_date_time_kst"][:16], "%Y-%m-%dT%H:%M").replace(tzinfo=KST).timestamp())
        except (KeyError, ValueError, TypeError):
            continue
        b = kis._bar(t, c.get("opening_price"), c.get("high_price"), c.get("low_price"), c.get("trade_price"))
        if b:
            out.append(b)
    out.sort()
    if rng == "1d":  # 업비트 일봉 기준(09시)부터
        start = int(datetime.combine(now_kst().date(), datetime.min.time()).replace(tzinfo=KST).timestamp()) + 9 * 3600
        if time.time() < start:
            start -= 86400
        out = [b for b in out if b[0] >= start]
    return out, {"1d": "5m", "1w": "1h", "1m": "1d"}[rng], "upbit"


def _ratio(a_bars, b_bars, mul_):
    """두 환율 일봉으로 교차 환율 (종가만)"""
    a = dict((datetime.fromtimestamp(x[0], KST).date(), x[4]) for x in a_bars)
    b = dict((datetime.fromtimestamp(x[0], KST).date(), x[4]) for x in b_bars)
    out = []
    for d in sorted(set(a) & set(b)):
        if b[d]:
            v = a[d] * b[d] if mul_ else a[d] / b[d]
            out.append((int(datetime(d.year, d.month, d.day, 7, tzinfo=KST).timestamp()), v, v, v, v))
    return out


def _kis_chart(k, sym, rng):
    if sym in ustreasury.WANT:
        return ustreasury.chart(sym, rng)
    if re.match(r"^K[FN]-", sym):  # 국내 지수선물 주간·야간
        return kisfut.chart(k, sym, rng)
    if sym in kis.KR_INDEX:
        code = kis.KR_INDEX[sym]
        if rng in ("1d", "1w"):
            try:
                pts = kis.kr_index_today(k, code) if rng == "1d" else kis.kr_index_week(k, code)
                if len(pts) >= (2 if rng == "1d" else 10):
                    return pts, KIND_OF[rng]
            except Exception:  # noqa: BLE001
                pass
            if rng == "1d":
                return None, None
            return kis.kr_index_daily(k, code)[-6:], "1d"
        return kis.kr_index_daily(k, code)[-23:], "1d"
    if re.match(r"^\d{6}\.(KS|KQ)$", sym):
        c = sym[:6]
        if rng == "1d":
            return kis.kr_stock_today(k, c), "5m"
        return (kis.kr_stock_week(k, c), "30m") if rng == "1w" else (kis.kr_stock_daily(k, c)[-23:], "1d")
    cs = kis.resolve_codes(kis.load_master())
    if sym in cs:
        cls, code = cs[sym][0], cs[sym][1]
        if rng == "1d":
            pts = kis.overseas_today(k, cls, code)
            return (pts, "5m") if len(pts) >= 2 else (None, None)
        pts = kis.overseas_daily(k, cls, code)
        return pts[-6:] if rng == "1w" else pts[-23:], "1d"
    if sym in ("EURKRW=X", "CNYKRW=X"):  # 한투 환율로 계산 (종가 선)
        if rng == "1d":
            return None, None
        pts = _ratio(kis.overseas_daily(k, "X", cs["KRW=X"][1]), kis.overseas_daily(k, "X", cs["EURUSD=X" if sym == "EURKRW=X" else "_CNY"][1]), sym == "EURKRW=X")
        return pts[-6:] if rng == "1w" else pts[-23:], "1d"
    if sym == "DX-Y.NYB":  # 달러인덱스: 환율 6개의 일봉으로 계산 (종가 선)
        if rng == "1d":
            return None, None
        ds = [{datetime.fromtimestamp(b[0], KST).date(): b[4] for b in kis.overseas_daily(k, "X", cs[s][1])}
              for s in ("EURUSD=X", "JPY=X", "_GBP", "_CAD", "_SEK", "_CHF")]
        pts = []
        for d in sorted(set.intersection(*[set(x) for x in ds])):
            v = kis.dollar_index(*[x[d] for x in ds])
            pts.append((int(datetime(d.year, d.month, d.day, 7, tzinfo=KST).timestamp()), v, v, v, v))
        return pts[-6:] if rng == "1w" else pts[-23:], "1d"
    not_stock = kis.OVERSEAS_IDS | kis.DERIVED_IDS | NO_YAHOO | set(x[0] for x in FX + CRYPTO)
    if US_RE.match(sym) and sym not in not_stock and not sym.startswith("^") and "=" not in sym:
        ex = (load_json(kis.EXCD_FILE, {}) or {}).get(sym)
        if not ex or not isinstance(ex, list):
            kis.us_stocks(k, [sym])
            ex = (load_json(kis.EXCD_FILE, {}) or {}).get(sym)
        if ex and isinstance(ex, list):
            if rng == "1d":
                return kis.us_bars(k, ex[0], ex[1], 5, 1), "5m"
            return (kis.us_bars(k, ex[0], ex[1], 30, 5), "30m") if rng == "1w" else (kis.us_daily(k, ex[0], ex[1]), "1d")
    return None, None


def get_chart(sym, rng):
    if rng not in CHART_TTL:
        raise ValueError("기간은 1d / 1w / 1m")
    if not SYMBOL_RE.match(sym or ""):
        raise ValueError("심볼을 확인해 주세요")
    cache = load_json(CHART_CACHE, {}) or {}
    key = sym + "|" + rng
    c = cache.get(key)
    if c and c.get("v") == 2 and time.time() - c.get("at", 0) < CHART_TTL[rng]:
        return c
    pts, kind, src, err = None, None, None, ""
    try:
        if UPBIT_RE.match(sym):
            pts, kind, src = _upbit_chart(sym, rng)
        else:
            key_, secret, _ = kis.credentials() if SRC["kis"] else ("", "", "")
            if key_:
                pts, kind = _kis_chart(kis.Kis(key_, secret), sym, rng)
                src = "kis" if pts else None
    except Exception as e:  # noqa: BLE001
        err = str(e)[:140]
    if not pts and sym not in NO_YAHOO and not UPBIT_RE.match(sym) and not re.match(r"^K[FN]-", sym) and SRC["yahoo"]:
        try:
            pts, kind, src = _yahoo_chart(sym, rng)
        except Exception as e:  # noqa: BLE001
            err = err or str(e)[:140]
    if not pts:
        log("차트 실패: %s %s · %s" % (sym, rng, err or "자료 없음"))
        if rng == "1m":  # DB에 쌓아 둔 일봉
            old_ = bars.load(sym)
            if len(old_) >= 2:
                return {"v": 2, "at": time.time(), "sym": sym, "range": rng, "kind": "1d", "src": "db", "points": old_, "stale": True}
        if c and c.get("v") == 2:
            return dict(c, stale=True)
        raise RuntimeError("차트 자료를 받지 못했어요" + (" · " + err if err else ""))
    res = {"v": 2, "at": time.time(), "sym": sym, "range": rng, "kind": kind, "src": src,
           "points": [[int(b[0])] + [round(float(x), 6) for x in b[1:5]] for b in pts if b and b[0]]}
    if rng == "1m":
        bars.save(sym, res["points"])
    cache = {kk: v for kk, v in cache.items() if time.time() - v.get("at", 0) < 86400}
    cache[key] = res
    save_json(CHART_CACHE, cache)
    return res


class Lock:
    def __enter__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self.f = open(LOCK, "w")
        deadline = time.time() + 60
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() > deadline:
                    raise RuntimeError("다른 시세 갱신이 끝나지 않았어요")
                time.sleep(0.5)

    def __exit__(self, *a):
        try:
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.f.close()
        except OSError:
            pass


def handle(req):
    op = req.get("op") or "refresh"
    apply_settings()
    if op == "re":  # 부동산(실거래가·관심단지) — scripts/realestate.py
        import realestate
        return realestate.handle(req)
    if op == "eco":  # 경제지표 — scripts/econ.py
        import econ
        return econ.handle(req)
    if op == "chart":  # 시세 갱신을 기다리지 않게 잠금 밖에서
        return {"ok": True, "chart": get_chart(str(req.get("symbol", "")), str(req.get("range", "")))}
    with Lock():
        cache = load_json(CACHE, None)
        age = time.time() - (cache or {}).get("fetched_at", 0)
        if op == "refresh":
            if cache and (age < MIN_FORCE_SEC or (not req.get("force") and age < FRESH_SEC)):
                cache["config"] = config(load_watch())
                cache["brief"] = read_brief()
                cache["morning"] = morning.view()
                c = common.settings()
                cache["settings"] = {"period_sec": c["market_period_sec"], "background": c["market_background"], "sources": dict(SRC)}
                return {"ok": True, "cached": True, "data": cache}
            return {"ok": True, "data": refresh()}
        if op == "watch-add":
            return {"ok": True, "data": watch_add(req.get("market", ""), str(req.get("symbol", "")), str(req.get("name", "")))}
        if op == "watch-remove":
            return {"ok": True, "data": watch_remove(req.get("market", ""), str(req.get("symbol", "")))}
        if op == "watch-set":  # 브라우저에서 바꾼 목록을 앱으로 옮길 때
            w = req.get("watch") or {}
            save_watch({k: [x for x in (w.get(k) or []) if isinstance(x, dict) and SYMBOL_RE.match(str(x.get("symbol", "")))] for k in ("kr", "us", "fx", "cr")})
            return {"ok": True, "data": refresh()}
    return {"ok": False, "error": "알 수 없는 요청"}


def kis_check():
    key, secret, frm = kis.credentials()
    if not key:
        print("한투 키가 없어요. kis.env.example을 kis.env로 복사하고 KIS_APP_KEY / KIS_APP_SECRET을 넣어 주세요.")
        return 1
    print("키: %s에서 읽음 (앱키 앞 4자리 %s…)" % (frm, key[:4]))
    k = kis.Kis(key, secret)
    try:
        k.access_token()
        print("접근토큰: OK")
    except Exception as e:  # noqa: BLE001
        print("접근토큰 실패: %s" % e)
        return 1
    watch = load_watch()
    t0 = time.time()
    q, br, rates, err, codes = kis_fetch(k, all_symbols(watch), watch)
    print("\n한투로 받은 시세 %d개 · 호출 %d번 · %.1f초" % (len(q), k.calls, time.time() - t0))
    print("시장 전체 상승·하락:", br)
    print("한국 금리:", [(r["n"], r["v"]) for r in rates] or "없음")
    print("\n해외지수·환율·금리·원자재 코드 (마스터에서 찾은 것) — 틀리면 kis_codes.json에 {\"^N225\": [\"W\", \"코드\"]}처럼 지정")
    for sym, cls, code in kis.OVERSEAS_WANT:
        c = codes.get(sym)
        ok = sym in q or sym.startswith("_") or (sym in kis.KR_RATE_NAMES and any(r["n"] == kis.KR_RATE_NAMES[sym] for r in rates))
        print("  %s%-10s → %s" % ("OK " if ok else "-- ", sym, ("%s %s (%s)" % (c[0], c[1], c[2])) if c else "목록에 없음"))
    for sym in sorted(kis.DERIVED_IDS):
        print("  %s%-10s → 한투 환율로 계산" % ("OK " if sym in q else "-- ", sym))
    if err:
        print("\n오류 %d개:" % len(err))
        for s in sorted(err)[:40]:
            print("  %s: %s" % (s, err[s]))
    return 0


def main(argv):
    if "--json" in argv:
        try:
            req = json.loads(sys.stdin.read() or "{}")
            res = handle(req)
            if isinstance(res.get("data"), dict):
                res["data"]["alerts"] = pricealert.view()  # 화면용 (시세 파일에는 안 씀)
        except Exception as e:  # noqa: BLE001
            log("error %s" % e)
            res = {"ok": False, "error": str(e)[:200], "data": load_json(CACHE, None)}
        sys.stdout.write(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
        return 0
    args = [a for a in argv if not a.startswith("-")]
    if args and args[0] == "kis-check":
        return kis_check()
    if args and args[0] == "chart" and len(args) >= 3:
        apply_settings()
        c = get_chart(args[1], args[2])
        print("%s %s: %d점 (%s, %s)" % (args[1], args[2], len(c["points"]), c["kind"], c["src"]))
        return 0
    if args and args[0] == "oi":
        apply_settings()
        key, secret, _ = kis.credentials()
        if not key:
            print("한투 키가 없어요")
            return 1
        print("부른 수:", update_oi(kis.Kis(key, secret), force=True))
        v = oi_view()
        for x in v["kr"]:
            print("%-6s %s 합계 %s 근월물 %s(%s) 전일 대비 %s" % (x["id"], x["date"], x["total"], x["front"], x["front_code"], x["d_total"]))
        for x in v["cot"]:
            print("%-3s %s 미결제 %s 투기 순매수 %s (%d주)" % (x["prod"], x["date"], x["oi"], x["net"], len(x["rows"])))
        if v.get("cot_error"):
            print("CFTC 오류:", v["cot_error"])
        return 0
    if args and args[0] == "names":
        rows = build_names(force=True)
        print("이름 목록 %d개 → data/market-names.js" % len(rows))
        for t in args[1:]:
            print(t, "→", find_name(t))
        return 0
    try:
        if args and args[0] == "add" and len(args) >= 3:
            data = watch_add(args[1], args[2], " ".join(args[3:]))
            print("추가했어요: %s" % data.get("_added"))
        elif args and args[0] == "remove" and len(args) >= 3:
            watch_remove(args[1], args[2])
            print("삭제했어요: %s" % args[2])
        else:
            with Lock():
                data = refresh()
            print("시세 %d종목 (실패 %d) · 뉴스 %d개 · %.1f초 → data/market-data.js" % (
                len(data["quotes"]), len(data["errors"]), len(data["news"]), data["took"]))
            if data["errors"]:
                print("받지 못한 종목: " + ", ".join(sorted(data["errors"])[:20]))
    except Exception as e:  # noqa: BLE001
        print("오류: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
