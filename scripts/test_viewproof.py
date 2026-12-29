"""'신호' 차트 자료 시험 (인터넷·DB 파일 없이): python3 scripts/test_viewproof.py"""
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chartview as V  # noqa: E402
import tradesig  # noqa: E402
import viewproof as P  # noqa: E402
import viewsig as S  # noqa: E402

N = 420
DAYS, _d = [], datetime(2025, 1, 2)
while len(DAYS) < N:
    if _d.weekday() < 5:
        DAYS.append(_d.strftime("%Y%m%d"))
    _d += timedelta(days=1)


def walk(seed, start=100.0, skip=()):
    r, c, out = random.Random(seed), start, []
    for d in DAYS:
        o = c * (1 + r.gauss(0, .004))
        c = o * (1 + r.gauss(0, .015))
        if d not in skip:
            out.append(dict(d=d, o=o, h=max(o, c) * (1 + abs(r.gauss(0, .005))), l=min(o, c) * (1 - abs(r.gauss(0, .005))), c=c, v=r.randint(500, 1500) * (3 if r.random() < .1 else 1)))
    return out


def used(kind, seed):
    """판단이 넘겨주는 것과 같은 모양의 자료와, 그 자료로 한 판단"""
    r = random.Random(seed)
    B = {s: walk(seed * 100 + i, skip=[d for d in DAYS if r.random() < .03] if s in ("^SOX", "^DJI", "^TNX") else ()) for i, s in enumerate(S.BARS)}
    for x in B["^TNX"]:  # 금리는 4% 언저리
        x.update({k: 3 + x[k] / 25 for k in "ohlc"})
    flow = [(d, r.gauss(0, 6e3), r.gauss(0, 6e3), r.gauss(0, 9e3)) for d in DAYS[-260:]]
    oi = [(DAYS[i], r.randint(200, 260)) for i in range(N - 200, N, 5)]
    rows = {"us": B["NQ=F"], "kr": B["^KS11"], "stock": walk(seed + 7)}[kind]
    chart = V.read(rows)
    ctx = S.market_us(B, oi) if kind == "us" else S.market_kr(B, flow) if kind == "kr" else S.market_stock(rows, B["^KS11"], flow, "LONG")
    return {"kind": kind, "rows": rows, "chart": chart, "B": B, "flow": flow, "oi": oi, "index": B["^KS11"], "indexName": "코스피"}, dict(chart, **ctx)


class Proof(unittest.TestCase):
    def test_ichimoku(self):  # 전환 9, 기준 26, 선행2 52, 26일 뒤에 그린다. 구름은 판단이 쓰는 것과 같아야 한다
        rows = walk(1)
        t, k, a, b = P.ichimoku(rows)
        for i in (60, 200, N - 1):
            self.assertAlmostEqual(t[i], (max(x["h"] for x in rows[i - 8:i + 1]) + min(x["l"] for x in rows[i - 8:i + 1])) / 2)
            self.assertAlmostEqual(k[i], (max(x["h"] for x in rows[i - 25:i + 1]) + min(x["l"] for x in rows[i - 25:i + 1])) / 2)
        for i in range(77, N):
            self.assertEqual((min(a[i], b[i]), max(a[i], b[i])), tradesig.cloud(rows, i))
        self.assertEqual((len(a), a[N - 1 + 26]), (N + 26, (t[-1] + k[-1]) / 2))
        self.assertIsNone(b[76])

    def test_last_value_is_the_judged_one(self):  # 아래 칸의 마지막 값이 가리키는 쪽 = 판단
        seen = set()
        for kind in ("us", "kr", "stock"):
            for seed in range(1, 13):
                u, views = used(kind, seed)
                ev = P.chart(u)["ev"]
                for k in S.WEIGHT[kind]:
                    ps = [p for p in ev.get(k, {}).get("panel", []) if "s" in p]
                    if not ps or views[k]["v"] is None:
                        continue
                    last = [[s for s in p["s"] if s is not None][-1] for p in ps]
                    self.assertEqual(max(-1, min(1, sum(last))) if k == "macro" else last[0], views[k]["v"], (kind, seed, k))
                    seen.add((k, views[k]["v"]))
        for k in ("semi", "breadth", "macro", "us", "foreign", "inst", "retail", "bigtwo", "kosdaq", "rel", "flow"):
            self.assertTrue({(k, 1), (k, -1)} <= seen, k)  # 롱·숏이 모두 나온 자료로 확인했나

    def test_every_view_has_proof(self):  # 모양이 없을 때의 역헤드앤숄더·쌍바닥만 빼고 모두 차트 근거가 있다
        for kind in ("us", "kr", "stock"):
            u, views = used(kind, 3)
            ev = P.chart(u)["ev"]
            for k in S.WEIGHT[kind]:
                self.assertTrue(k in ev or (k in ("hs", "double") and not views[k].get("pts")), (kind, k))

    def test_shape_points(self):  # 모양의 꼭짓점은 실제 봉의 저점·고점이고, 넥라인·무효 가격은 판단과 같다
        found = 0
        for seed in range(200):
            rows = walk(seed)
            r = V.read(rows)
            for k in ("hs", "double"):
                g = r[k]
                if not g.get("pts"):
                    continue
                found += 1
                for j, (i, p) in enumerate(g["pts"]):
                    low = (j % 2 == 0) == (g["v"] > 0)
                    self.assertAlmostEqual(p, rows[i]["l" if low else "h"])
                self.assertEqual([i for i, _ in g["pts"]], sorted(i for i, _ in g["pts"]))
                e = P.shape(rows, r, tradesig.sma([x["c"] for x in rows], 20), tradesig.sma([x["c"] for x in rows], 120), 250)[k]
                self.assertEqual([s[2] for s in e["seg"]], [g["neck"], g["level"], g["target"]])
                self.assertAlmostEqual(e["path"][0][1], rows[len(rows) - 250 + e["path"][0][0]]["l" if g["v"] > 0 else "h"])
        self.assertGreater(found, 20)

    def test_overnight(self):  # 12/24 국내 장이 끝난 뒤의 미국 장은 다음 국내 장 자리에 놓인다
        days = ["20261222", "20261223", "20261224"]
        us = [dict(d=d, c=c) for d, c in (("20261221", 100), ("20261222", 110), ("20261223", 99), ("20261224", 99 * 1.02))]
        p = P._overnight("", days, us, 1)
        self.assertEqual((p["v"], p["s"]), ([None, 10, -10, 2], [None, 1, -1, 1]))
        self.assertEqual(P._overnight("", days, us[:3], 1)["v"], [None, 10, -10, None])  # 아직 미국 장이 안 열렸으면 비어 있다

    def test_expiry(self):
        days = [d for d in (datetime(2026, 12, 1) + timedelta(days=i) for i in range(24)) if d.weekday() < 5]
        e = P.expiries([d.strftime("%Y%m%d") for d in days], S.third_friday)
        self.assertEqual(e, [[13, "동시만기"], [len(days) - 1 + 16, "만기"]])  # 12/18, 이듬해 1/15 (평일로 16일 뒤)

    def test_year(self):  # 1년치 모두. 1년이 250봉보다 짧은 시장도 250봉은 보여 준다
        days, d = [], datetime(2025, 1, 1)
        while d <= datetime(2026, 12, 28):
            days.append(d.strftime("%Y%m%d"))
            d += timedelta(days=1)
        self.assertEqual(days[-P.year(days)], "20251228")
        week = [d for d in days if datetime.strptime(d, "%Y%m%d").weekday() < 4]
        self.assertEqual((P.year(week), P.year(week[:90])), (250, 90))

    def test_write_once(self):
        u, _ = used("kr", 2)
        with tempfile.TemporaryDirectory() as tmp:
            path = tmp + "/c.js"
            a = P.write({"^KS11": u}, path)
            os.utime(path, (1, 1))
            self.assertEqual((P.write({"^KS11": u}, path), os.path.getmtime(path)), (a, 1))
            u["rows"][-1]["c"] += 1
            self.assertNotEqual(P.write({"^KS11": u}, path), a)


if __name__ == "__main__":
    unittest.main()
