"""일봉 기록 (data/market.db 의 bars 표)

한 달 차트를 누를 때마다 새로 받지 않도록, 시세를 갱신할 때 일봉을 조금씩 받아 쌓아 둔다.
- 종목마다 6시간에 한 번(국내는 장이 열린 뒤 오늘 봉이 없으면 30분 뒤 다시), 못 받으면 30분 뒤 다시. 한 번에 BUDGET초까지만.
- 지난 봉은 지우지 않는다. 다만 액면분할·선물 월물 교체로 겹치는 날의 값이 달라지면 예전 값은 버리고 새 값으로 다시 시작.
- 화면용: data/market-bars.js (window.MARKET_BARS) — 앱이 다른 요청을 처리하는 중이어도 바로 읽을 수 있다.
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import marketdb
from common import DATA_DIR, KST, now_kst

OUT_JS = os.path.join(DATA_DIR, "market-bars.js")
EVERY, RETRY, BUDGET, WORKERS, UPBIT_MAX = 6 * 3600, 1800, 4.0, 4, 12
SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (sym TEXT NOT NULL, d TEXT NOT NULL, t INTEGER, o REAL, h REAL, l REAL, c REAL, PRIMARY KEY (sym, d));
CREATE TABLE IF NOT EXISTS bars_at (sym TEXT PRIMARY KEY, at REAL, err TEXT);
"""
_kr = re.compile(r"^(\d{6}\.(KS|KQ)|\^K\w+|KF-\w+)$").match


def _db():
    c = marketdb.connect()
    c.executescript(SCHEMA)
    return c


def _day(t):
    return datetime.fromtimestamp(t, KST).strftime("%Y%m%d")


def _keep(sym):
    return 31 if sym.startswith("KRW-") else 23


def _save(c, sym, pts):
    rows = {_day(b[0]): b for b in pts if b and b[0]}
    if not rows:
        return
    old = dict(c.execute("SELECT d, c FROM bars WHERE sym=?", (sym,)))
    for d in sorted(rows)[:-2]:  # 최근 이틀은 아직 바뀔 수 있어서 빼고 비교
        if old.get(d) and abs(rows[d][4] / old[d] - 1) > .02:
            c.execute("DELETE FROM bars WHERE sym=?", (sym,))
            break
    c.executemany("INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?,?)",
                  [(sym, d, int(b[0])) + tuple(round(float(x), 6) for x in b[1:5]) for d, b in rows.items()])


def save(sym, pts):
    """상세 창에서 받은 한 달 차트도 같이 쌓는다"""
    c = _db()
    try:
        _save(c, sym, pts)
        c.execute("INSERT OR REPLACE INTO bars_at VALUES (?,?,'')", (sym, time.time()))
        c.commit()
    finally:
        c.close()


def load(sym):
    c = _db()
    try:
        return [list(r) for r in c.execute("SELECT t,o,h,l,c FROM bars WHERE sym=? ORDER BY d DESC LIMIT ?", (sym, _keep(sym)))][::-1]
    finally:
        c.close()


def _due(sym, at, err, last, now):
    age = time.time() - at
    if err:
        return age >= RETRY
    if _kr(sym) and now.weekday() < 5 and now.strftime("%H%M") >= "0905" and (last or "") < now.strftime("%Y%m%d"):
        return age >= RETRY  # 장이 열렸는데 오늘 봉이 없음 (휴장일이면 30분마다 한 번 확인)
    return age >= EVERY


def fill(fetch, syms):
    """fetch(종목) → [(epoch, 시, 고, 저, 종)]. 받은 종목 수, 못 받은 {종목: 이유}"""
    t0, now = time.time(), now_kst()
    c = _db()
    try:
        at = {r[0]: (r[1] or 0, r[2]) for r in c.execute("SELECT sym, at, err FROM bars_at")}
        last = dict(c.execute("SELECT sym, MAX(d) FROM bars GROUP BY sym"))
        todo = [s for s in syms if _due(s, at.get(s, (0, ""))[0], at.get(s, (0, ""))[1], last.get(s), now)]
        todo.sort(key=lambda s: (s.startswith("KRW-"), at.get(s, (0, ""))[0]))  # 주식·지수 먼저, 오래된 것부터
        coins = [s for s in todo if s.startswith("KRW-")][:UPBIT_MAX]
        todo = [s for s in todo if not s.startswith("KRW-")]

        def one(s):
            if time.time() - t0 > BUDGET:
                return s, None, None  # 다음 갱신 때 이어서
            try:
                p = fetch(s)
                return (s, p, "") if p else (s, [], "일봉 자료 없음")
            except Exception as e:  # noqa: BLE001
                return s, [], str(e)[:140] or "실패"
        got, bad = 0, {}
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            res = list(ex.map(one, todo))
        t0 = time.time()
        for s in coins:  # 업비트는 한꺼번에 물으면 429 → 하나씩 간격을 두고, 막히면 다음 갱신 때 이어서
            r = one(s)
            if r[2] and "429" in r[2]:
                break
            res.append(r)
            time.sleep(.15)
        for s, p, err in res:
            if err is None:
                continue
            if err:
                bad[s] = err
            else:
                got += 1
                _save(c, s, p)
            c.execute("INSERT OR REPLACE INTO bars_at VALUES (?,?,?)", (s, time.time(), err))
        c.commit()
        if got or not os.path.exists(OUT_JS):
            _write(c, syms)
        return got, bad
    finally:
        c.close()


def _write(c, syms):
    at = dict(c.execute("SELECT sym, at FROM bars_at WHERE err=''"))
    out = {}
    for s in syms:
        r = c.execute("SELECT t,o,h,l,c FROM bars WHERE sym=? ORDER BY d DESC LIMIT ?", (s, _keep(s))).fetchall()
        if len(r) >= 2:
            out[s] = {"at": int(at.get(s) or 0), "p": r[::-1]}
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.MARKET_BARS = " + json.dumps(out, separators=(",", ":")) + ";\n")
    os.replace(tmp, OUT_JS)
