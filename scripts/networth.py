"""투자 탭 '내 성과'의 순자산과 자산 비중 (scripts/perf.py가 불러 쓴다)

- 저장: data/gallery.db
    perf_item      투자 상품이 아닌 것(예금·집·연금·대출 …) : 이름과 종류
    perf_item_val  그 값을 적은 달과 금액. 적지 않은 달은 앞서 적은 값이 이어진다. 0을 적으면 그 달부터 없는 것
    perf_class     상품 → 자산군 (직접 고친 것만. 나머지는 이름으로 짐작)
    perf_meta      k='target' : 자산군별 목표 비중(%), 합이 100
- 순자산 = 투자 상품 평가금액 + 자산 − 빚.  비중은 투자 상품과 '현금·예금'만으로 계산한다(집·연금·빚은 뺌).
- 표 이름이 perf_로 시작하므로 MCP 서버(mcp_server.py)에서 읽을 수 없다.
"""
import json
import os
import re

from common import DATA_DIR, now_kst

GROUPS = {"cash": "현금·예금", "home": "부동산", "pension": "연금·보험", "etc": "기타 자산", "loan": "대출", "deposit": "받은 보증금"}
DEBT = ("loan", "deposit")
CLASSES = ("국내주식", "해외주식", "채권", "금·원자재", "가상자산", "현금", "기타")
SCHEMA = """
CREATE TABLE IF NOT EXISTS perf_item (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, grp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS perf_item_val (item INTEGER NOT NULL, ym TEXT NOT NULL, value INTEGER NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (item, ym));
CREATE TABLE IF NOT EXISTS perf_class (name TEXT PRIMARY KEY, cls TEXT NOT NULL);
"""
BRAND = re.compile(r"^(KODEX|TIGER|RISE|KBSTAR|ACE|KINDEX|SOL|HANARO|ARIRANG|PLUS|KOSEF|KIWOOM|KoAct|TIME(FOLIO)?|WON|히어로즈|마이티|FOCUS|TREX|BNK|1Q|UNICORN|파워|DAISHIN343|ITF|에셋플러스|VITA|TRUSTON|HK|마이다스)\s", re.I)
RULES = (  # 위에서부터 먼저 맞는 것
    ("현금", r"예수금|\bCMA\b|MMF|MMDA|\bRP\b|발행어음|파킹|CD\s*(1년)?금리|KOFR|SOFR|머니마켓|정기예금|예금|적금|외화현금"),
    ("가상자산", r"비트코인|이더리움|BITCOIN|ETHEREUM|\bETHER\b|가상자산|솔라나|리플"),
    ("채권", r"국채|국고채|채권|회사채|금융채|은행채|통안|단기채|특수채|크레딧|\bBOND\b|TREASURY"),
    ("금·원자재", r"금현물|골드(?!만)|금선물|은선물|원유|구리|원자재|천연가스|농산물|\bGOLD\b(?!MAN)|\bSILVER\b|\bOIL\b"),
)
ABROAD = re.compile(r"미국|글로벌|차이나|중국|일본|인도|러시아|유럽|베트남|대만|선진국|신흥국|이머징|브라질|멕시코|독일|나스닥|S&P|다우존스|필라델피아|항셍|니케이|\bUS\b|\bUSA\b|월드|WORLD|테슬라|엔비디아|애플|팔란티어", re.I)
_YM = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$").match
_names = {"at": 0, "kr": set(), "us": set()}


def _known():
    """상장 종목 이름 목록 (한투 종목 마스터로 만든 data/market-names.js)"""
    path = os.path.join(DATA_DIR, "market-names.js")
    try:
        at = os.path.getmtime(path)
        if at != _names["at"]:
            with open(path, encoding="utf-8") as f:
                s = f.read()
            d = json.loads(s[s.index("=") + 1:].strip().rstrip(";"))
            key = lambda x: re.sub(r"\s", "", str(x)).upper()  # noqa: E731
            _names.update(at=at, kr={key(r[0]) for r in d if r[2] == "kr"}, us={key(r[i]) for r in d if r[2] == "us" for i in (0, 1, 3) if r[i]})  # [이름, 코드, 시장, 영문·별명]
    except (OSError, ValueError, IndexError, TypeError):
        pass
    return _names


def guess(name):
    """상품 이름으로 자산군을 짐작. 모르면 '기타'"""
    n = str(name).strip()
    for c, rx in RULES:
        if re.search(rx, n, re.I):
            return c
    k, known = re.sub(r"\s", "", n).upper(), _known()
    if BRAND.match(n) or "펀드" in n or "투자신탁" in n:
        return "해외주식" if ABROAD.search(n) else "국내주식"
    if k in known["kr"] or re.sub(r"(\d?우[A-C]?|우선주)$", "", k) in known["kr"]:
        return "국내주식"
    if k in known["us"] or not re.search(r"[가-힣]", n):
        return "해외주식"
    return "해외주식" if ABROAD.search(n) else "기타"


def view(c, names):
    c.executescript(SCHEMA)
    vals = {}
    for r in c.execute("SELECT item, ym, value FROM perf_item_val ORDER BY ym"):
        vals.setdefault(r["item"], []).append([r["ym"], r["value"]])
    fixed = {r["name"]: r["cls"] for r in c.execute("SELECT * FROM perf_class")}
    t = c.execute("SELECT v FROM perf_meta WHERE k='target'").fetchone()
    return {"items": [{"id": r["id"], "name": r["name"], "grp": r["grp"], "vals": vals.get(r["id"], [])} for r in c.execute("SELECT * FROM perf_item ORDER BY id")],
            "cls": {n: [fixed.get(n) or guess(n), int(n in fixed)] for n in names},
            "target": json.loads(t[0]) if t else None, "groups": GROUPS, "debt": DEBT, "classes": CLASSES}


def handle(c, sub, req, won, fail):
    """바꾸기. won: 금액 읽기, fail: 사용자에게 보일 오류 (둘 다 perf.py 것)"""
    c.executescript(SCHEMA)
    now = now_kst()
    if sub == "nw-item":  # 새로 넣기 / 그 달 값 고치기
        ym, name, grp = str(req.get("ym") or ""), re.sub(r"\s+", " ", str(req.get("name") or "")).strip()[:40], req.get("grp")
        if not _YM(ym) or ym > now.strftime("%Y-%m"):
            raise fail("달을 확인해 주세요")
        if req.get("value") in (None, ""):
            raise fail("금액을 적어 주세요")
        v = won(req["value"])
        row = c.execute("SELECT id, name FROM perf_item WHERE id=?", (req.get("id"),)).fetchone() if req.get("id") else None
        if req.get("id") and not row:
            raise fail("이미 지운 항목이에요")
        if not row:
            if not name or grp not in GROUPS:
                raise fail("이름과 종류를 정해 주세요")
            if c.execute("SELECT 1 FROM perf_item WHERE name=?", (name,)).fetchone():
                raise fail("같은 이름이 있어요. 그 줄의 금액을 고쳐 주세요")
            i = c.execute("INSERT INTO perf_item (name, grp) VALUES (?,?)", (name, grp)).lastrowid
        else:
            i = row["id"]
        c.execute("INSERT OR REPLACE INTO perf_item_val VALUES (?,?,?,?)", (i, ym, v, now.isoformat(timespec="seconds")))
    elif sub == "nw-del":
        c.execute("DELETE FROM perf_item_val WHERE item=?", (req.get("id"),))
        c.execute("DELETE FROM perf_item WHERE id=?", (req.get("id"),))
    elif sub == "nw-cls":
        n, k = str(req.get("name") or ""), req.get("cls")
        if k == guess(n) or not k:
            c.execute("DELETE FROM perf_class WHERE name=?", (n,))
        elif k in CLASSES and n:
            c.execute("INSERT OR REPLACE INTO perf_class VALUES (?,?)", (n, k))
        else:
            raise fail("자산군을 확인해 주세요")
    elif sub == "nw-target":
        t = {}
        for k, v in (req.get("target") or {}).items():
            try:
                x = round(float(str(v or 0).replace("%", "")), 1)
            except ValueError:
                raise fail("목표 비중은 숫자로 적어 주세요")
            if k not in CLASSES or not 0 <= x <= 100:
                raise fail("목표 비중은 0~100으로 적어 주세요")
            if x:
                t[k] = x
        if t and abs(sum(t.values()) - 100) > 0.05:
            raise fail("목표 비중의 합이 100%%가 되게 적어 주세요 (지금 %g%%)" % round(sum(t.values()), 1))
        c.execute("DELETE FROM perf_meta WHERE k='target'")
        if t:
            c.execute("INSERT INTO perf_meta VALUES ('target', ?)", (json.dumps(t, ensure_ascii=False),))
    c.commit()
