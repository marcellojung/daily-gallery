"""투자 탭 '신호' 차트에 직접 그은 선 저장. 판단(viewsig)에는 쓰지 않는다.

- 저장: data/gallery.db 의 view_line (심볼마다 한 줄, 날마다 백업됨) → 화면용 data/view-lines.js
- 화면 요청: 앱 → admin.py op "lines" {sym, lines: 그 심볼의 선 전부} (시세 갱신을 기다리지 않는 줄)
- 선 = {id, t: "l" 추세선 | "h" 수평선, a: [날짜, 가격], b: [날짜, 가격], n: 두 점 사이의 봉 수, x: 오른쪽으로 연장 0·1, f: 어느 봉에 그었나(30·60분, 없으면 일봉)}. 수평선은 a만 쓴다.
  날짜는 일봉이면 YYYYMMDD, 분봉이면 YYYYMMDDHHMM.
"""
import json
import math
import os
import re
from datetime import datetime

import db
from common import DATA_DIR, now_kst

OUT_JS = os.path.join(DATA_DIR, "view-lines.js")
MAX = 100  # 심볼마다
SCHEMA = "CREATE TABLE IF NOT EXISTS view_line (sym TEXT PRIMARY KEY, lines TEXT NOT NULL, at TEXT NOT NULL);"
_SYM, _ID = re.compile(r"^[A-Za-z0-9.^=\-]{1,24}$").match, re.compile(r"^[a-z0-9]{1,24}$").match


def _con():
    c = db.connect()
    c.executescript(SCHEMA)
    return c


def _point(p):
    d, v = p
    datetime.strptime(d, "%Y%m%d%H%M" if len(d) == 12 else "%Y%m%d")
    if len(d) not in (8, 12) or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 1e13:
        raise ValueError("point")
    return [d, v]


def clean(m):
    """화면이 보낸 선 하나를 정해진 모양으로만 남긴다. 틀리면 ValueError"""
    if m["t"] not in ("l", "h") or not _ID(m["id"]):
        raise ValueError("line")
    out = {"id": m["id"], "t": m["t"], "a": _point(m["a"])}
    if m["t"] == "l":
        n = int(m["n"])
        out.update(b=_point(m["b"]), n=n, x=1 if m.get("x") else 0)
        if not 0 <= n <= 5000 or out["a"][0] > out["b"][0]:
            raise ValueError("order")
        if len(out["a"][0]) != len(out["b"][0]) or (len(out["a"][0]) == 12) != (m.get("f") in (30, 60)):
            raise ValueError("step")
        if m.get("f"):
            out["f"] = m["f"]
    return out


def view(c):
    return {s: json.loads(t) for s, t in c.execute("SELECT sym, lines FROM view_line ORDER BY sym")}


def save(sym, lines):
    if not _SYM(sym):
        raise ValueError("sym")
    if len(lines) > MAX:
        raise ValueError("많음")
    rows = [clean(m) for m in lines]
    c = _con()
    try:
        if rows:
            c.execute("INSERT OR REPLACE INTO view_line VALUES (?,?,?)", (sym, json.dumps(rows, separators=(",", ":")), now_kst().isoformat(timespec="seconds")))
        else:
            c.execute("DELETE FROM view_line WHERE sym=?", (sym,))
        c.commit()
        every = view(c)
    finally:
        c.close()
    tmp = OUT_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.VIEW_LINES = %s;\n" % json.dumps(every, separators=(",", ":")).replace("</", "<\\/"))
    os.replace(tmp, OUT_JS)
    return len(rows)


def handle(req):
    try:
        return {"ok": True, "n": save(str(req.get("sym", "")), req.get("lines") or [])}
    except (ValueError, TypeError, KeyError) as e:
        return {"ok": False, "error": "선은 한 차트에 %d개까지 그을 수 있어요" % MAX if str(e) == "많음" else "선을 저장하지 못했어요"}
