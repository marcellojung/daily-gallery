"""'신호' 판단 시험 (인터넷·DB 파일 없이): python3 scripts/test_viewsig.py"""
import os
import random
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chartview as V  # noqa: E402
import viewsig as S  # noqa: E402
from common import KST  # noqa: E402


def bars(closes, wide=.5):
    d0 = datetime(2025, 1, 1)
    return [dict(d=(d0 + timedelta(days=i)).strftime("%Y%m%d"), o=c, h=c + wide, l=c - wide, c=c, v=100) for i, c in enumerate(closes)]


def path(*points):
    """(며칠 뒤, 값)을 곧게 이은 종가"""
    out, (i0, v0) = [], points[0]
    for i, v in points[1:]:
        out += [v0 + (v - v0) * k / (i - i0) for k in range(i - i0)]
        i0, v0 = i, v
    return out + [v0]


INV = path((0, 130), (150, 120), (160, 108), (168, 116), (180, 98), (192, 117), (202, 108), (206, 111))


class Chart(unittest.TestCase):
    def test_short(self):
        self.assertEqual(V.read(bars([100.0] * (V.NEED - 1))), {})

    def test_shoulders(self):
        r = V.read(bars(INV))["hs"]
        self.assertEqual((r["v"], r["done"]), (1, False))
        self.assertAlmostEqual(r["level"], 107.5, delta=.6)   # 오른어깨 저점
        self.assertGreater(r["target"], r["neck"])

    def test_shoulders_upside_down(self):  # 위아래를 뒤집으면 판단도 뒤집힌다
        self.assertEqual(V.read(bars([240 - c for c in INV]))["hs"]["v"], -1)

    def test_shoulder_broken(self):  # 오른어깨가 깨지면 모양이 사라진다
        self.assertEqual(V.read(bars(INV + [109, 106, 103]))["hs"]["v"], 0)

    def test_ma120_distance(self):  # 바로 위 = 받침, 바로 아래 = 천장, 한참 아래 = 목표일 뿐
        base = [100 + (i % 2) * .2 for i in range(200)]
        got = [V.read(bars(base + [100.1 + d]))["ma120"]["v"] for d in (.8, -.8, -4)]
        self.assertEqual(got, [1, -1, 0])

    def test_box(self):
        up, down = V.read(bars(path((0, 100), (199, 130)))), V.read(bars(path((0, 130), (199, 100))))
        self.assertEqual((up["box"]["v"], down["box"]["v"]), (-1, 1))

    def test_no_future(self):  # 뒤에 어떤 봉이 붙어도 그날 판단은 그대로
        random.seed(3)
        c = [100.0]
        for _ in range(400):
            c.append(c[-1] * (1 + random.gauss(0, .015)))
        b = bars(c, 1.2)
        self.assertEqual(V.read(b[:300]), V.read([dict(x) for x in b][:300]))
        for v in V.read(b[:300]).values():
            self.assertIn(v["v"], (-1, 0, 1, None))


class Signal(unittest.TestCase):
    def test_closed(self):
        at = lambda *a: datetime(2026, 12, *a, tzinfo=KST)  # noqa: E731
        self.assertEqual(S.closed_until("^KS11", at(28, 15, 59)), "20261227")  # 장중 봉은 쓰지 않는다
        self.assertEqual(S.closed_until("^KS11", at(28, 16, 0)), "20261228")
        self.assertEqual(S.closed_until("NQ=F", at(29, 7, 0)), "20261227")
        self.assertEqual(S.closed_until("NVDA", at(29, 7, 15)), "20261228")

    def test_refetch_after_close(self):  # 15:20에 받았으면 16시 뒤에 다시 받을 때가 된다
        at = datetime(2026, 12, 28, 15, 20, tzinfo=KST).timestamp()
        self.assertGreaterEqual(at, S.closed_at("^KS11", datetime(2026, 12, 28, 15, 50, tzinfo=KST)))
        self.assertLess(at, S.closed_at("^KS11", datetime(2026, 12, 28, 16, 5, tzinfo=KST)))

    def judge(self, **v):
        b = bars(INV)
        return S.judge("kr", {k: {"v": x, "fact": ""} for k, x in v.items()}, b, V.read(b))

    def test_score(self):
        self.assertEqual(self.judge(box=1, ma120=1)["score"], 100)
        self.assertEqual(self.judge(box=1, ma120=-1)["side"], "FLAT")
        self.assertEqual(self.judge(box=1, ma120=None)["score"], 100)        # 자료 없는 관점은 빼고 센다
        self.assertEqual(self.judge(box=-1, expiry=1)["score"], -100)        # 만기는 참고만

    def test_stop_side(self):  # 롱이면 깨지는 가격이 아래, 숏이면 위
        up, dn = self.judge(box=1), self.judge(box=-1)
        self.assertLess(up["stop"], up["px"])
        self.assertGreater(dn["stop"], dn["px"])

    def test_every_view_named(self):
        for w in S.WEIGHT.values():
            self.assertFalse(set(w) - set(S.NAMES))

    def test_oi_skips_empty_week(self):
        q = {s: bars([100.0 + i for i in range(30)]) for s in S.BARS}
        self.assertNotIn("oi", S.market_us(q, [("20250110", 0), ("20250117", 300)]))

    def test_edge(self):  # 시험에서 나은 것이 확인된 롱만 edge. 관망·숏은 언제나 아니다
        x = dict(sym="A", name="a", bar="20261228", px=1, score=0, views=[{"k": "box", "w": 3, "v": 1}])
        keep = S.TESTED["us"]["ok"]
        try:
            for ok, side, want in ((False, "LONG", False), (True, "LONG", True), (True, "SHORT", False), (True, "FLAT", False)):
                S.TESTED["us"]["ok"] = ok
                self.assertIs(S.signals({"us": dict(x, side=side), "stocks": []})[0]["edge"], want)
        finally:
            S.TESTED["us"]["ok"] = keep

    def test_fill(self):  # 한투 일봉 받기: 오늘 봉 제외, 끝난 장마다 한 번, 안 나온 봉은 다시, 옛 값이 바뀌면 처음부터
        days, d = [], datetime(2026, 12, 23, tzinfo=KST)
        while len(days) < 700:
            days += [d.strftime("%Y%m%d")] if d.weekday() < 5 else []
            d -= timedelta(days=1)
        clock, calls, px, gone = [datetime(2026, 12, 23, 8, 0, tzinfo=KST)], [], [100.0], set()

        def page(k, sym, end):
            calls.append(sym)
            return {x: (px[0],) * 4 + (0,) for x in [x for x in days if x <= end.strftime("%Y%m%d") and x not in gone][:100]}
        with tempfile.TemporaryDirectory() as tmp:
            def db():
                c = sqlite3.connect(tmp + "/t.db")
                c.executescript(S.SCHEMA)
                return c

            def bars_of():
                c = db()
                r = dict(c.execute("SELECT d, c FROM view_bars"))
                c.close()
                return r

            def run():
                del calls[:]
                with mock.patch.object(time, "time", lambda: clock[0].timestamp()):
                    return S.fill(None)
            with mock.patch.multiple(S, _db=db, page=page, now_kst=lambda: clock[0], BARS=["^KS11"]):
                self.assertEqual(run(), (1, {}))
                got = bars_of()
                self.assertGreaterEqual(len(got), S.HAVE)
                self.assertEqual(max(got), "20261222")            # 아직 움직이는 오늘 봉은 없다
                clock[0] = clock[0].replace(hour=15)
                run()
                self.assertEqual(calls, [])                       # 새로 끝난 장이 없으면 묻지 않는다
                gone.add("20261223")
                clock[0] = clock[0].replace(hour=16, minute=5)
                run()
                self.assertEqual((len(calls), max(bars_of())), (1, "20261222"))
                run()
                self.assertEqual(calls, [])                       # 봉이 안 나왔으면 30분 뒤에 다시
                gone.clear()
                clock[0] += timedelta(minutes=31)
                run()
                self.assertEqual((len(calls), max(bars_of())), (1, "20261223"))
                px[0] = 50.0                                      # 액면분할: 옛 값이 모두 바뀜
                clock[0] += timedelta(days=1)
                run()
                self.assertGreater(len(calls), 1)
                self.assertEqual(set(bars_of().values()), {50.0})

    def test_stale_flow(self):  # 마지막 장의 수급이 없으면 전날 것을 쓰지 않는다
        class C:
            def execute(self, *_):
                return self
            def fetchall(self):
                return [("20261224", 1, 1, 1), ("20261223", 1, 1, 1)]
        self.assertEqual(len(S._flow(C(), "^KS11", "20261224")), 2)
        self.assertEqual(S._flow(C(), "^KS11", "20261228"), [])

    def test_record(self):
        day = lambda d, st, sc, nx=None, at="05:50", rules=S.RULES: {"date": d, "published": "%s-%s-%sT%s+09:00" % (d[:4], d[4:6], d[6:], at), "us": {"stance": 0, "next": None}, "kr": {"stance": st, "next": nx},  # noqa: E731
                                                                      "calc": {"us": {"score": 5, "rules": rules}, "kr": {"score": sc, "rules": rules}}}
        etf = [dict(d=d, o=100.0, c=c) for d, c in (("20261228", 90.0), ("20261229", 101.0), ("20261230", 102.0), ("20270104", 97.0))]
        log = [day(S.RULES, 2, 50, 1),                              # 규칙을 만든 날까지는 세지 않는다
               day("20261229", 1, 20, 1), day("20261230", -1, 30, -1),
               day("20270102", 0, 40, -1),                          # 쉬는 날 올린 말은 다음 열린 장으로
               day("20270104", 1, 9, 1, at="10:00"),                # 장이 열린 뒤에 올라온 말은 '다음 장' 기록에서 뺀다
               day("20270105", 1, 9, None, rules="20270105")]       # 다른 규칙으로 낸 점수는 섞지 않는다
        r = S.record(log, etf)
        self.assertEqual({k: r["kr"][k] for k in ("n", "said", "same", "next", "hit", "gain")}, {"n": 4, "said": 3, "same": 2, "next": 3, "hit": 2, "gain": .67})
        self.assertEqual(S.record([], etf)["kr"]["next"], 0)

    def test_first_run(self):  # 처음 설치해 자료가 하나도 없어도 멈추지 않는다
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S.marketdb, "DB", d + "/m.db"), mock.patch.object(S, "BRIEF", d + "/b.json"), mock.patch.object(S, "LOG", d + "/l.json"):
            v = S.view({"kr": [{"symbol": "005930.KS", "name": "가"}], "us": [{"symbol": "NVDA", "name": "나"}]})
        self.assertEqual(([x["n"] for x in v["stocks"]], "us" in v, "kr" in v), ([0, 0], False, False))

    def test_expiry(self):
        self.assertEqual(S.third_friday(2026, 12).day, 18)
        self.assertEqual(S.second_thursday(2027, 1).day, 14)


if __name__ == "__main__":
    unittest.main()
