"""투자 탭 '가격 알림': 관심종목이 목표가·매수 희망가·손절가에 닿으면 맥 알림. 주문은 하지 않는다.

- 시세를 갱신할 때마다(market.refresh) 방금 받은 값으로 확인한다. 받지 못해 지난 값을 쓰는 종목은 건너뛴다.
- 앱이 꺼져 있어도 30분 예약 실행(update.py)이 알림을 건 종목만 받아 확인한다(market.alert_check).
- 한 번 울리면 멈추고, 값을 바꾸거나 '다시 켜기'를 누르면 다시 지켜본다.
- 새 매매 신호(tradesig)도 종목·신호·날짜마다 한 번 알린다 (관리 탭 '새 매매 신호 알림').
- 저장: data/gallery.db 의 alert_rule·alert_sig (날마다 백업됨) → 화면용 data/price-alerts.js
- 화면 요청: 앱 → admin.py op "alert" (시세 갱신을 기다리지 않는 줄)
"""
import json
import math
import os

import osdep
import common
import db
from common import DATA_DIR, load_json, mac_notify, now_kst

KINDS = {"target": ("목표가", "이상", 1), "buy": ("매수 희망가", "이하", -1), "stop": ("손절가", "이하", -1)}
OUT_JS = os.path.join(DATA_DIR, "price-alerts.js")
SCHEMA = """
CREATE TABLE IF NOT EXISTS alert_rule (sym TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, set_at TEXT NOT NULL,
  hit_at TEXT, hit_px REAL, PRIMARY KEY (sym, kind));
CREATE TABLE IF NOT EXISTS alert_sig (sym TEXT NOT NULL, code TEXT NOT NULL, d TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (sym, code, d));
"""


class AlertError(ValueError):
    pass


def _con():
    c = db.connect()
    c.executescript(SCHEMA)
    return c


def _now():
    return now_kst().isoformat(timespec="seconds")


def _names(watch):
    """관심종목 {심볼: 이름} (watchlist.json의 설명 줄은 뺀다)"""
    return {x["symbol"]: x.get("name") or x["symbol"] for k in ("kr", "us", "fx", "cr") for x in watch.get(k) or []}


def reached(kind, value, px):
    return px >= value if KINDS[kind][2] > 0 else px <= value


def num(v, cur="", sym=""):
    """화면(invest.js decOf)과 같은 자릿수"""
    a = abs(v)
    d = 0 if cur == "KRW" and a >= 100 and not sym.startswith("^") and not sym.endswith("=X") else 8 if 0 < a < .01 else 2 if a >= 1 else 4 if a >= .1 else 5
    return "{:,.{}f}".format(v, d)


def view(c=None):
    own = c is None
    c = c or _con()
    try:
        return {"rules": [dict(zip(("s", "k", "v", "hit", "px"), r))
                          for r in c.execute("SELECT sym, kind, value, hit_at, hit_px FROM alert_rule ORDER BY sym, kind")]}
    finally:
        if own:
            c.close()


def armed(watch):
    """아직 울리지 않은 알림이 걸린 관심종목"""
    names, c = _names(watch), _con()
    try:
        return [r[0] for r in c.execute("SELECT DISTINCT sym FROM alert_rule WHERE hit_at IS NULL ORDER BY sym") if r[0] in names]
    finally:
        c.close()


def _write(v):
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.PRICE_ALERTS = %s;\n" % json.dumps(v, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    os.replace(tmp, OUT_JS)
    return v


# ---------------------------------------------------------------- 화면에서 저장
def _value(kind, v):
    if v is None or str(v).strip() == "":
        return None
    try:
        n = float(str(v).replace(",", ""))
    except ValueError:
        n = float("nan")
    if not math.isfinite(n) or not 0 < n < 1e13:
        raise AlertError("%s는 0보다 큰 숫자로 적어 주세요" % KINDS[kind][0])
    return n


def save(sym, values, rearm=False):
    """values: {종류: 값 또는 빈칸(지우기)}. 그대로인 값은 건드리지 않는다. rearm이면 울린 것도 다시 켠다."""
    import market
    if sym not in _names(market.load_watch()):
        raise AlertError("관심종목에 넣은 종목만 알림을 걸 수 있어요")
    new = {k: _value(k, values[k]) for k in KINDS if k in values}
    q = ((load_json(market.CACHE, {}) or {}).get("quotes") or {}).get(sym) or {}
    c = _con()
    try:
        old = {k: (v, hit) for k, v, hit in c.execute("SELECT kind, value, hit_at FROM alert_rule WHERE sym=?", (sym,))}
        for k, v in new.items():
            if v is None:
                c.execute("DELETE FROM alert_rule WHERE sym=? AND kind=?", (sym, k))
                continue
            if k in old and math.isclose(old[k][0], v, rel_tol=1e-9) and not (rearm and old[k][1]):
                continue
            if q.get("p") and reached(k, v, q["p"]):  # 저장하자마자 울리지 않게
                raise AlertError("지금 가격이 이미 %s %s. 값을 확인해 주세요" % (KINDS[k][0], "이상이에요" if KINDS[k][2] > 0 else "이하예요"))
            c.execute("INSERT OR REPLACE INTO alert_rule VALUES (?,?,?,?,NULL,NULL)", (sym, k, v, _now()))
        c.commit()  # 하나라도 틀리면 여기까지 오지 않아 아무것도 바뀌지 않는다
        return _write(view(c))
    finally:
        c.close()


def handle(req):
    sub = req.get("sub") or "view"
    try:
        if sub == "save":
            return {"ok": True, "alerts": save(str(req.get("symbol", "")), req.get("values") or {}, bool(req.get("rearm")))}
        if sub == "test":
            return {"ok": True} if mac_notify("이렇게 알려 드려요. 알림이 잘 보이면 준비 끝이에요.", "가격 알림 시험") else {"ok": False, "error": osdep.words("맥 알림을 보내지 못했어요")}
        return {"ok": True, "alerts": view()}
    except AlertError as e:
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------- 시세를 받은 뒤 확인
def check(quotes, watch, mul=None, signals=None):
    """방금 받은 시세로 알림을 보낸다. 보낸 알림 문장들을 돌려준다. 맥 알림이 실패하면 표시하지 않고 다음 갱신 때 다시."""
    names, sent, c = _names(watch), [], _con()
    try:
        for sym, kind, value in c.execute("SELECT sym, kind, value FROM alert_rule WHERE hit_at IS NULL").fetchall():
            q = quotes.get(sym) or {}
            px = q.get("p")
            if sym not in names or kind not in KINDS or q.get("stale") or not px or px <= 0 or not reached(kind, value, px):
                continue
            label, word, _ = KINDS[kind]
            m = (mul or {}).get(sym, 1)
            title, text = "%s 도달 · %s" % (label, names[sym]), "지금 %s (%s %s %s)" % (num(px * m, q.get("cur"), sym), label, num(value * m, q.get("cur"), sym), word)
            if mac_notify(text, title):
                c.execute("UPDATE alert_rule SET hit_at=?, hit_px=? WHERE sym=? AND kind=? AND value=? AND hit_at IS NULL", (_now(), px, sym, kind, value))
                c.commit()
                sent.append(title + " — " + text)
        new = []
        if signals and common.settings()["alert_signals"]:
            have = set(tuple(r) for r in c.execute("SELECT sym, code, d FROM alert_sig"))
            new = [(s, g["code"], g["d"], bool(x.get("live"))) for s, x in (signals.get("items") or {}).items() if s in names
                   for g in x.get("sig") or [] if g.get("now") and (s, g["code"], g["d"]) not in have]
        if new:
            label = lambda code: (signals.get("names") or {}).get(code, [code])[0]  # noqa: E731
            text = ", ".join("%s %s%s" % (names[s], label(code), "(장중)" if live else "") for s, code, _, live in new[:5])
            text += " 외 %d건" % (len(new) - 5) if len(new) > 5 else ""
            if mac_notify(text, "새 매매 신호 %d건" % len(new)):
                c.executemany("INSERT OR IGNORE INTO alert_sig VALUES (?,?,?,?)", [n[:3] + (_now(),) for n in new])
                c.commit()
                sent.append("새 매매 신호 — " + text)
        if sent:
            _write(view(c))
        return sent
    finally:
        c.close()
