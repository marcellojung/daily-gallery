"""투자 탭 '가격 알림': 관심종목이 목표가·매수 희망가·손절가에 닿으면 맥 알림과 텔레그램으로 알린다. 주문은 하지 않는다.

- 시세를 갱신할 때마다(market.refresh) 방금 받은 값으로 확인한다. 받지 못해 지난 값을 쓰는 종목은 건너뛴다.
- 앱이 꺼져 있어도 30분 예약 실행(update.py)이 알림을 건 종목만 받아 확인한다(market.alert_check).
- 종류마다 값을 MAX개까지 둔다. 닿은 값만 멈추고, '다시 켜기'를 누르면 다시 지켜본다.
- 텔레그램(telegram.py)은 연결해 두었을 때만. 보낼 말을 alert_out에 적어 두고 보내서, 인터넷이 끊겨도 다음 확인 때 다시 보낸다.
- 새 매매 신호(tradesig)도 종목·신호·날짜마다 한 번 알린다 (관리 탭 '새 매매 신호 알림').
- 저장: data/gallery.db 의 alert_rule·alert_sig·alert_out (날마다 백업됨) → 화면용 data/price-alerts.js
- 화면 요청: 앱 → admin.py op "alert" (시세 갱신을 기다리지 않는 줄)
"""
import json
import math
import os
from datetime import timedelta

import osdep
import common
import db
import telegram
from common import DATA_DIR, load_json, mac_notify, now_kst

KINDS = {"target": ("목표가", "이상", 1), "buy": ("매수 희망가", "이하", -1), "stop": ("손절가", "이하", -1)}
MAX = 5            # 종류마다 둘 수 있는 값
LATE = 24          # 이만큼(시간) 지나도록 못 보낸 텔레그램 알림은 버린다. 하루 지난 가격은 알려도 헷갈리기만 한다
OUT_JS = os.path.join(DATA_DIR, "price-alerts.js")
RULE = """CREATE TABLE IF NOT EXISTS alert_rule (sym TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, set_at TEXT NOT NULL,
  hit_at TEXT, hit_px REAL, PRIMARY KEY (sym, kind, value));"""
SCHEMA = RULE + """
CREATE TABLE IF NOT EXISTS alert_sig (sym TEXT NOT NULL, code TEXT NOT NULL, d TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (sym, code, d));
CREATE TABLE IF NOT EXISTS alert_out (id INTEGER PRIMARY KEY, at TEXT NOT NULL, text TEXT NOT NULL);
"""


class AlertError(ValueError):
    pass


def _con():
    c = db.connect()
    c.executescript(SCHEMA)
    if not _many(c):  # 예전 표는 종류마다 값이 하나뿐이다. 다른 실행과 겹치지 않게 잠근 뒤 한 번 더 보고 옮긴다
        with c:
            c.execute("BEGIN IMMEDIATE")
            if not _many(c):
                c.execute("ALTER TABLE alert_rule RENAME TO alert_rule_old")
                c.execute(RULE)
                c.execute("INSERT INTO alert_rule SELECT sym, kind, value, set_at, hit_at, hit_px FROM alert_rule_old")
                c.execute("DROP TABLE alert_rule_old")
    return c


def _many(c):
    return any(r[1] == "value" and r[5] for r in c.execute("PRAGMA table_info(alert_rule)"))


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
                          for r in c.execute("SELECT sym, kind, value, hit_at, hit_px FROM alert_rule ORDER BY sym, kind, value")],
                "tg": telegram.view()}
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
    """values: {종류: [값…]}. 적은 종류는 그 목록으로 바꾸고(빈 목록이면 모두 지움), 그대로인 값은 울린 표시까지 둔다.

    rearm이면 목록에 적은 값만 다시 켜고 나머지는 건드리지 않는다."""
    import market
    if sym not in _names(market.load_watch()):
        raise AlertError("관심종목에 넣은 종목만 알림을 걸 수 있어요")
    new = {}
    for k in KINDS:
        if k in values:
            many = values[k] if isinstance(values[k], (list, tuple)) else [values[k]]  # 고치기 전에 열어 둔 화면은 값을 하나만 보낸다
            new[k] = sorted({v for v in (_value(k, x) for x in many) if v is not None})
            if len(new[k]) > MAX:
                raise AlertError("%s는 %d개까지 둘 수 있어요" % (KINDS[k][0], MAX))
    q = ((load_json(market.CACHE, {}) or {}).get("quotes") or {}).get(sym) or {}
    c, mul = _con(), market.FX_UNIT.get(sym, 1)
    try:
        for k, want in new.items():
            old = {v: hit for v, hit in c.execute("SELECT value, hit_at FROM alert_rule WHERE sym=? AND kind=?", (sym, k))}
            same = {v: next((o for o in old if math.isclose(o, v, rel_tol=1e-9)), None) for v in want}
            if not rearm:
                c.executemany("DELETE FROM alert_rule WHERE sym=? AND kind=? AND value=?", [(sym, k, o) for o in old if o not in same.values()])
            for v, o in same.items():
                if o is not None and not (rearm and old[o]):
                    continue
                if q.get("p") and reached(k, v, q["p"]):  # 저장하자마자 울리지 않게
                    raise AlertError("지금 가격이 이미 %s(%s) %s. 값을 확인해 주세요" % (KINDS[k][0], num(v * mul, q.get("cur"), sym), "이상이에요" if KINDS[k][2] > 0 else "이하예요"))
                c.execute("INSERT OR REPLACE INTO alert_rule VALUES (?,?,?,?,NULL,NULL)", (sym, k, v if o is None else o, _now()))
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
            text, title = "이렇게 알려 드려요. 알림이 잘 보이면 준비 끝이에요.", "가격 알림 시험"
            how = mac_notify(text, title, "#invest/all")
            if telegram.on():
                telegram.send(title + "\n" + text)
            return {"ok": True, "how": how, "alerts": view()} if how else {"ok": False, "error": osdep.words("맥 알림을 보내지 못했어요. 맥 설정 › 알림 › 데일리 갤러리에서 알림을 켜 주세요")}
        if sub == "tg-token":
            telegram.set_token(req.get("token"))
        elif sub == "tg-link":
            telegram.link()
        elif sub == "tg-off":
            telegram.off()
        c = _con()
        try:
            return {"ok": True, "alerts": _write(view(c)) if sub.startswith("tg-") else view(c)}
        finally:
            c.close()
    except (AlertError, telegram.TelegramError) as e:
        return {"ok": False, "error": str(e), "alerts": view()}


# ---------------------------------------------------------------- 텔레그램으로 보낼 말
def waiting():
    """아직 텔레그램으로 보내지 못한 알림이 있나"""
    if not telegram.on():
        return False
    c = _con()
    try:
        return c.execute("SELECT 1 FROM alert_out LIMIT 1").fetchone() is not None
    finally:
        c.close()


def flush(c):
    """적어 둔 말을 차례로 보낸다. 보낸 것만 지우고, 막히면 멈췄다가 다음 확인 때 이어서 보낸다"""
    old = (now_kst() - timedelta(hours=LATE)).isoformat(timespec="seconds")
    c.execute("DELETE FROM alert_out WHERE at < ? OR ?", (old, not telegram.on()))
    c.commit()
    for i, text in c.execute("SELECT id, text FROM alert_out ORDER BY id").fetchall():
        try:
            telegram.send(text)
        except telegram.TelegramError:
            return
        c.execute("DELETE FROM alert_out WHERE id=?", (i,))
        c.commit()


# ---------------------------------------------------------------- 시세를 받은 뒤 확인
def check(quotes, watch, mul=None, signals=None):
    """방금 받은 시세로 알림을 보낸다. 보낸 알림 문장들을 돌려준다. 맥 알림도 텔레그램도 안 되면 표시하지 않고 다음 갱신 때 다시."""
    names, sent, hits, c = _names(watch), [], {}, _con()
    try:
        for sym, kind, value in c.execute("SELECT sym, kind, value FROM alert_rule WHERE hit_at IS NULL ORDER BY value").fetchall():
            q = quotes.get(sym) or {}
            px = q.get("p")
            if sym in names and kind in KINDS and not q.get("stale") and px and px > 0 and reached(kind, value, px):
                hits.setdefault((sym, kind), []).append(value)  # 목표가 둘을 한꺼번에 넘었으면 알림은 하나로
        for (sym, kind), values in hits.items():
            q, m, (label, word, _) = quotes[sym], (mul or {}).get(sym, 1), KINDS[kind]
            title = "%s 도달 · %s" % (label, names[sym])
            text = "지금 %s (%s %s %s)" % (num(q["p"] * m, q.get("cur"), sym), label, " · ".join(num(v * m, q.get("cur"), sym) for v in values), word)
            tg = telegram.on()
            if mac_notify(text, title, sym) or tg:
                c.executemany("UPDATE alert_rule SET hit_at=?, hit_px=? WHERE sym=? AND kind=? AND value=? AND hit_at IS NULL", [(_now(), q["p"], sym, kind, v) for v in values])
                if tg:
                    c.execute("INSERT INTO alert_out (at, text) VALUES (?,?)", (_now(), title + "\n" + text))
                c.commit()
                sent.append(title + " — " + text)
        flush(c)
        new = []
        if signals and common.settings()["alert_signals"]:
            have = set(tuple(r) for r in c.execute("SELECT sym, code, d FROM alert_sig"))
            new = [(s, g["code"], g["d"], bool(x.get("live"))) for s, x in (signals.get("items") or {}).items() if s in names
                   for g in x.get("sig") or [] if g.get("now") and (s, g["code"], g["d"]) not in have]
        if new:
            label = lambda code: (signals.get("names") or {}).get(code, [code])[0]  # noqa: E731
            text = ", ".join("%s %s%s" % (names[s], label(code), "(장중)" if live else "") for s, code, _, live in new[:5])
            text += " 외 %d건" % (len(new) - 5) if len(new) > 5 else ""
            if mac_notify(text, "새 매매 신호 %d건" % len(new), common.go_to(n[0] for n in new)):
                c.executemany("INSERT OR IGNORE INTO alert_sig VALUES (?,?,?,?)", [n[:3] + (_now(),) for n in new])
                c.commit()
                sent.append("새 매매 신호 — " + text)
        if sent:
            _write(view(c))
        return sent
    finally:
        c.close()
