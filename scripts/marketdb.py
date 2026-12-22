"""투자 탭이 쌓아 두는 기록 (SQLite, data/market.db)

- 국내 지수선물 미결제약정: 한투는 지난 날짜의 미결제 수량을 주지 않아서, 시세를 받을 때(장중 5분마다)
  전광판 값을 여기에 쌓아 추이를 만든다. 첫날은 근월물의 '전일 대비'로 전날 값 하나를 채운다.
- 해외(미국) 선물 미결제약정: 한투의 CFTC 주간 자료(투자자별 미결제 추이)를 12시간마다 받아 저장.
- 뉴스: 받은 Google 뉴스 기사를 모두 남긴다(같은 제목은 한 번). 화면은 최근 것만 보여 주고, 받기에 실패한 분류는 여기서 최근 기사를 꺼내 쓴다.

시세·차트 캐시는 그대로 JSON 파일(data/*.json)이고, 날마다 쌓이는 것만 여기 둔다.
"""
import os
import sqlite3
import time
from datetime import datetime, timedelta

from common import DATA_DIR, KST, now_kst

DB = os.path.join(DATA_DIR, "market.db")
KR_EVERY = 300          # 장중 국내 미결제 저장 간격(초)
COT_EVERY = 12 * 3600   # CFTC 자료 받는 간격(초)

SCHEMA = """
CREATE TABLE IF NOT EXISTS kr_oi (
  product TEXT NOT NULL, date TEXT NOT NULL, hhmm TEXT NOT NULL,
  total INTEGER, front INTEGER, front_code TEXT, price REAL,
  PRIMARY KEY (product, date, hhmm));
CREATE TABLE IF NOT EXISTS cot (
  prod TEXT NOT NULL, date TEXT NOT NULL, oi INTEGER,
  spec_l INTEGER, spec_s INTEGER, spread INTEGER, hedge_l INTEGER, hedge_s INTEGER,
  PRIMARY KEY (prod, date));
CREATE TABLE IF NOT EXISTS news (
  key TEXT PRIMARY KEY, cat TEXT, title TEXT, source TEXT, url TEXT, t TEXT, seen_at TEXT);
CREATE INDEX IF NOT EXISTS news_cat_t ON news (cat, t);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.executescript(SCHEMA)
    cols = [r[1] for r in c.execute("PRAGMA table_info(news)")]
    for col in ("nm", "sym", "mk"):  # 관심종목 뉴스: 종목 이름·심볼·시장
        if col not in cols:
            c.execute("ALTER TABLE news ADD COLUMN %s TEXT" % col)
    return c


def _meta(c, k, default=None):
    r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def _set_meta(c, k, v):
    c.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, str(v)))


def _prev_weekday(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def kr_due(c, now=None):
    now = now or now_kst()
    last = float(_meta(c, "kr_at", 0) or 0)
    if not c.execute("SELECT 1 FROM kr_oi LIMIT 1").fetchone():
        return True  # 처음 한 번은 언제든
    if now.weekday() >= 5:
        return False
    hm = now.strftime("%H%M")
    if "0900" <= hm <= "1550":
        return time.time() - last >= KR_EVERY
    # 장 끝난 뒤 그날 마감 값을 한 번
    close_ts = now.replace(hour=15, minute=46, second=0, microsecond=0).timestamp()
    return hm > "1550" and last < close_ts


def save_kr(c, items, prev_front=None, now=None):
    """items: kis.kr_futures_oi() 결과, prev_front: {상품: (전일 근월물 미결제, 근월물 코드)}"""
    now = now or now_kst()
    hm = now.strftime("%H%M")
    if now.weekday() < 5 and hm >= "0900":
        day, hm = now.date(), min(hm, "1545")
    else:  # 장 시작 전·주말엔 전광판이 지난 거래일 값 → 그날 마감으로
        day, hm = _prev_weekday(now.date() + timedelta(days=1)) if now.weekday() >= 5 else _prev_weekday(now.date()), "1545"
    ds = day.strftime("%Y%m%d")
    for it in items:
        if it.get("error"):
            continue
        f = it.get("front") or {}
        c.execute("INSERT OR REPLACE INTO kr_oi VALUES (?,?,?,?,?,?,?)",
                  (it["id"], ds, hm, it.get("total"), f.get("oi"), f.get("code"), f.get("price")))
        pf = (prev_front or {}).get(it["id"])
        if pf and pf[0] is not None:
            pd_ = _prev_weekday(day).strftime("%Y%m%d")
            if not c.execute("SELECT 1 FROM kr_oi WHERE product=? AND date=?", (it["id"], pd_)).fetchone():
                c.execute("INSERT INTO kr_oi VALUES (?,?,?,?,?,?,?)", (it["id"], pd_, "1545", None, int(pf[0]), pf[1], None))
    _set_meta(c, "kr_at", time.time())
    c.commit()


def cot_due(c):
    return time.time() - float(_meta(c, "cot_at", 0) or 0) >= COT_EVERY


def save_cot(c, prod, rows):
    for ds, r in rows.items():
        c.execute("INSERT OR REPLACE INTO cot VALUES (?,?,?,?,?,?,?,?)",
                  (prod, ds, r["oi"], r["spec_l"], r["spec_s"], r["spread"], r["hedge_l"], r["hedge_s"]))
    c.commit()


def mark_cot(c, error=""):
    _set_meta(c, "cot_at", time.time())
    _set_meta(c, "cot_error", error)
    c.commit()


def _news_key(x):
    import re
    return x.get("cat", "") + ":" + re.sub(r"\W+", "", x.get("title") or "")[:60]


def save_news(c, items):
    now = now_kst().isoformat(timespec="seconds")
    for x in items:
        if x.get("stale") or not x.get("title"):
            continue
        c.execute("INSERT OR IGNORE INTO news (key, cat, title, source, url, t, seen_at, nm, sym, mk) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (_news_key(x), x.get("cat"), x.get("title"), x.get("source"), x.get("url"), x.get("t"), now, x.get("nm"), x.get("sym"), x.get("mk")))
    c.commit()


def recent_news(c, cat, n=15, hours=48):
    since = (now_kst() - timedelta(hours=hours)).isoformat(timespec="seconds")
    rows = c.execute("SELECT cat, title, source, url, t FROM news WHERE cat=? AND t>=? ORDER BY t DESC LIMIT ?", (cat, since, n)).fetchall()
    return [{"cat": r[0], "title": r[1], "source": r[2], "url": r[3], "t": r[4]} for r in rows]


def _epoch(ds, hm):
    try:
        return int(datetime.strptime(ds + hm, "%Y%m%d%H%M").replace(tzinfo=KST).timestamp())
    except ValueError:
        return None


def build(c, kr_names, cot_names, days=60, weeks=26):
    """화면용: {kr: [...], cot: [...], kr_at, cot_at, cot_error}"""
    kr = []
    since = (now_kst() - timedelta(days=days * 1.5)).strftime("%Y%m%d")
    for pid, name in kr_names:
        rows = c.execute("SELECT date, hhmm, total, front, front_code, price FROM kr_oi WHERE product=? AND date>=? ORDER BY date, hhmm",
                         (pid, since)).fetchall()
        if not rows:
            continue
        daily = {}
        for ds, hm, tot, fr, code, pr in rows:
            daily[ds] = [ds, tot, fr, pr, code]  # 그날 마지막 기록
        dl = [daily[d] for d in sorted(daily)][-days:]
        last = rows[-1]
        today = [[_epoch(r[0], r[1]), r[2], r[3]] for r in rows if r[0] == last[0] and r[2] is not None]
        prev = dl[-2] if len(dl) >= 2 else None
        kr.append({"id": pid, "name": name, "date": last[0], "hhmm": last[1], "total": last[2], "front": last[3], "front_code": last[4],
                   "price": last[5], "d_total": (last[2] - prev[1]) if prev and prev[1] is not None and last[2] is not None else None,
                   "d_front": (last[3] - prev[2]) if prev and prev[2] is not None and last[3] is not None and prev[4] == last[4] else None,
                   "daily": [[d[0], d[1], d[2], d[3]] for d in dl], "today": today})
    cot = []
    for prod, name, mk in cot_names:
        rows = c.execute("SELECT date, oi, spec_l, spec_s, hedge_l, hedge_s FROM cot WHERE prod=? ORDER BY date DESC LIMIT ?",
                         (prod, weeks)).fetchall()[::-1]
        if not rows:
            continue
        last, prev = rows[-1], rows[-2] if len(rows) >= 2 else None
        cot.append({"prod": prod, "name": name, "market": mk, "date": last[0], "oi": last[1], "net": last[2] - last[3],
                    "d_oi": last[1] - prev[1] if prev else None, "d_net": (last[2] - last[3]) - (prev[2] - prev[3]) if prev else None,
                    "rows": [[r[0], r[1], r[2] - r[3], r[4] - r[5]] for r in rows]})
    return {"kr": kr, "cot": cot, "kr_at": float(_meta(c, "kr_at", 0) or 0), "cot_at": float(_meta(c, "cot_at", 0) or 0),
            "cot_error": _meta(c, "cot_error", "") or ""}
