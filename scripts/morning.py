#!/usr/bin/env python3
"""투자 탭 '내 종목 브리핑': 아침마다 관심종목에 밤사이 새로 생긴 일만 모은다. AI는 부르지 않고 모아 둔 자료로 계산한다.

  python3 scripts/morning.py          # 지금 만들어 보기 (알림 없이)

- 담는 것: 지난 장에서 크게 움직인 종목, 새 매매 신호, 새 공시, 알림가에 가까워진 종목, 그 종목을 다룬 새 요약, 외국인·기관 순매수.
- 때: 예약 실행(update.py)에서 아침 수집이 끝난 뒤 하루 한 번. 수집이 늦어지면 10시에는 그대로 만든다. 오전에 만든 것만 맥 알림을 보낸다.
- '새로 생긴 것'은 지난 브리핑 뒤로 본다 (처음이거나 사흘이 넘었으면 최근 하루).
- 저장: data/morning.json (마지막 것 하나). 화면에는 시세 자료(market.refresh)에 실려 간다.
"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import flow  # noqa: E402
import mentions  # noqa: E402
import pricealert  # noqa: E402
import tradesig  # noqa: E402
from common import DATA_DIR, load_json, mac_notify, now_kst, save_json  # noqa: E402

PATH = os.path.join(DATA_DIR, "morning.json")
MOVE = {"kr": 3.0, "us": 3.0, "fx": 2.0, "cr": 5.0}  # 이만큼 움직이면 눈에 띄는 것으로 (%)
NEAR = 3.0        # 알림가까지 남은 폭 (%)
FROM, LATEST, NOON = 7, 10, 12


# ---------------------------------------------------------------- 고르기 (자료만 받아 계산)
def pick(x):
    """한 종목의 자료 → 화면에 보일 한 줄. notes는 [{"k": 종류, "t": 글, "id"·"no": 이어질 곳}]"""
    notes, score = [], 0.0
    big = x.get("chp") is not None and x.get("fresh", True) and abs(x["chp"]) >= MOVE[x["mk"]]
    if big:
        score += abs(x["chp"]) / MOVE[x["mk"]]
    for g in x.get("signals") or []:
        notes.append({"k": "sig", "t": g + " 신호"})
        score += 3
    for a in x.get("alerts") or []:
        notes.append({"k": "alert", "t": a})
        score += 3
    for d in (x.get("disc") or [])[:3]:
        notes.append({"k": "disc", "t": d["t"], "no": d["no"]})
        score += 2
    if len(x.get("disc") or []) > 3:
        notes.append({"k": "more", "t": "공시 %d건 더" % (len(x["disc"]) - 3)})
    vids = x.get("videos") or []
    for v, ideas in sorted(vids, key=lambda p: not p[1])[:2]:  # 투자 아이디어에 이름이 나온 것부터
        notes.append({"k": "video", "t": ideas[0] if ideas else v.get("one_liner") or v["title"], "id": v["id"], "from": v["channel"]})
    if len(vids) > 2:
        notes.append({"k": "more", "t": "요약 %d건 더" % (len(vids) - 2)})
    score += min(len(vids), 3)
    return {"s": x["s"], "n": x["n"], "mk": x["mk"], "chp": x.get("chp"), "d": x.get("d"), "fresh": x.get("fresh", True), "big": big, "flow": x.get("flow"),
            "notes": notes, "score": round(score, 2), "count": {"sig": len(x.get("signals") or []), "disc": len(x.get("disc") or []), "alert": len(x.get("alerts") or []), "video": len(vids)}}


def headline(rows):
    """알림 한 줄"""
    pct = lambda v: "%s%.1f%%" % ("+" if v > 0 else "−" if v < 0 else "", abs(v))  # noqa: E731
    moves = sorted((r for r in rows if r["big"]), key=lambda r: -abs(r["chp"]))
    out = [", ".join("%s %s" % (r["n"], pct(r["chp"])) for r in moves[:3]) + (" 외 %d종목" % (len(moves) - 3) if len(moves) > 3 else "")] if moves else []
    total = {k: sum(r["count"][k] for r in rows) for k in ("sig", "alert", "disc", "video")}
    out += ["%s %d건" % (label, total[k]) for k, label in (("sig", "새 신호"), ("alert", "알림가"), ("disc", "새 공시"), ("video", "다룬 요약")) if total[k]]
    return " · ".join(out) or "밤사이 눈에 띄는 일이 없었어요"


# ---------------------------------------------------------------- 자료 모으기
def _bars(c, sym):
    """마감된 마지막 봉 → (날짜, 등락률)"""
    r = c.execute("SELECT d, c FROM sig_bars WHERE sym=? AND d<? ORDER BY d DESC LIMIT 2", (sym, tradesig._today(sym))).fetchall()
    return (r[0][0], round((r[0][1] / r[1][1] - 1) * 100, 2)) if len(r) == 2 and r[1][1] else (None, None)


def _alerts(sym, px, rules, since):
    out = []
    for r in rules:
        if r["s"] != sym:
            continue
        label = pricealert.KINDS[r["k"]][0]
        if r["hit"]:
            if r["hit"] >= since:
                out.append("%s 도달" % label)
        elif px and abs(r["v"] / px - 1) * 100 <= NEAR:
            out.append("%s까지 %.1f%%" % (label, abs(r["v"] / px - 1) * 100))
    return out


def _won(v):
    a = abs(v)
    return ("+" if v > 0 else "−" if v < 0 else "") + ("%.1f조" % (a / 1e4) if a >= 1e4 else "%s억" % format(int(round(a)), ","))


def _discs(sym, old, since):
    import company
    try:
        c = company.view(sym).get("company") or {}
    except Exception as e:  # noqa: BLE001
        print("브리핑 공시 실패 %s: %s" % (sym, e), flush=True)
        return []
    return [d for d in c.get("disc") or [] if d["d"] >= since and d["no"] not in old]


def gather(now, last):
    import db
    import market
    cache = market.handle({"op": "refresh"}).get("data") or load_json(market.CACHE, {}) or {}
    quotes, sig, watch = cache.get("quotes") or {}, cache.get("signals") or {}, market.load_watch()
    try:
        since = datetime.fromisoformat(last["at"])
    except (KeyError, TypeError, ValueError):
        since = None
    if not since or now - since > timedelta(days=3):
        since = now - timedelta(days=1)
    con = db.connect()
    try:
        vids = [v for v in db.all_videos(con) if (v.get("first_seen_at") or "") >= since.isoformat()]
    finally:
        con.close()
    rules, seen_bars, rows = pricealert.view()["rules"], last.get("bars") or {}, []
    c = tradesig._db()
    try:
        flows = flow.view([x["symbol"] for x in watch.get("kr", [])])
        for mk in ("kr", "us", "cr", "fx"):
            for w in watch.get(mk) or []:
                s, q = w["symbol"], quotes.get(w["symbol"]) or {}
                d, chp = _bars(c, s)
                if mk in ("cr", "fx") or chp is None:  # 하루 종일 거래되는 것은 지금 시세로
                    chp = None if q.get("stale") else q.get("chp")
                seen = seen_bars.get(s) or ""
                fresh = mk in ("cr", "fx") or d is None or d != seen  # 주말·휴장으로 지난 브리핑과 같은 장이면 다시 떠들지 않는다
                x = (sig.get("items") or {}).get(s) or {}
                f = (flows.get(s) or [None])[-1]
                rows.append({"s": s, "n": w.get("name") or s, "mk": mk, "chp": chp, "d": d, "fresh": fresh,
                             "signals": [(sig.get("names") or {}).get(g["code"], [g["code"]])[0] for g in x.get("sig") or []
                                         if d and (seen < g["d"] <= d if seen else g["d"] == d)],
                             "alerts": _alerts(s, q.get("p"), rules, since.isoformat(timespec="seconds")),
                             "disc": _discs(s, last.get("discs") or [], (since - timedelta(days=1)).strftime("%Y%m%d")) if mk == "kr" else [],
                             "videos": mentions.find(vids, s, w.get("name") or s),
                             "flow": "외국인 %s · 기관 %s" % (_won(f[2] or 0), _won(f[3] or 0)) if f and f[0] == d and fresh else ""})
    finally:
        c.close()
    return rows


def make(notify=False, now=None):
    now, last = now or now_kst(), load_json(PATH, {}) or {}
    if last.get("date") == now.strftime("%Y-%m-%d"):  # 오늘 것을 다시 만들 때는 그 전 브리핑과 견준다
        last = last.get("prev") or {}
    raw = gather(now, last)
    rows = [pick(x) for x in raw]
    out = {"date": now.strftime("%Y-%m-%d"), "at": now.isoformat(timespec="seconds"), "head": headline(rows),
           "rows": sorted((r for r in rows if r["score"]), key=lambda r: -r["score"]), "quiet": [{k: r[k] for k in ("s", "n", "chp", "fresh")} for r in rows if not r["score"]],
           "bars": {x["s"]: x["d"] for x in raw if x["d"]}, "discs": [d["no"] for x in raw for d in x["disc"]],
           "prev": {k: last.get(k) for k in ("at", "bars", "discs")} if last else {}}
    save_json(PATH, out)
    try:
        import market
        market.put_morning()
    except Exception as e:  # noqa: BLE001
        print("브리핑을 화면에 넣지 못함 (다음 시세 갱신 때 들어감): %s" % e, flush=True)
    if notify:
        mac_notify(out["head"], "내 종목 브리핑", "#invest/all")
    return out


def due(now, collected):
    """오늘 것을 만들 때인지. collected: 아침 자동 수집이 끝났는지"""
    if not common.settings()["morning_brief"] or now.hour < FROM or (load_json(PATH, {}) or {}).get("date") == now.strftime("%Y-%m-%d"):
        return False
    return collected or now.hour >= LATEST


def run_if_due(collected, online=lambda: True):
    """예약 실행이 30분마다 부른다. 만들었으면 기록할 한 줄"""
    now = now_kst()
    if not due(now, collected) or not online():  # 인터넷이 없으면 30분 뒤에 다시
        return ""
    return "내 종목 브리핑: " + make(notify=now.hour < NOON, now=now)["head"]


def view(now=None):
    """화면용: 오늘 만든 것만"""
    b = load_json(PATH, {}) or {}
    return {k: b[k] for k in ("date", "at", "head", "rows", "quiet")} if b.get("date") == (now or now_kst()).strftime("%Y-%m-%d") else None


def handle(_req):
    make()
    return {"ok": True, "morning": view()}


if __name__ == "__main__":
    r = make()
    print(r["head"])
    for x in r["rows"]:
        print("%s %s%% %s %s" % (x["n"], x["chp"], x["flow"] or "", " / ".join(n["t"] for n in x["notes"])))
    print("조용함:", ", ".join(x["n"] for x in r["quiet"]))
