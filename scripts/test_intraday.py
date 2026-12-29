"""'신호' 차트의 30분·1시간 봉 시험 (임시 DB와 가짜 한투로, 인터넷 없이): python3 scripts/test_intraday.py"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import admin  # noqa: E402
import intraday as I  # noqa: E402
import kis  # noqa: E402
import marketdb  # noqa: E402
from common import KST  # noqa: E402

FUT, US, KR, IX = "NQ=F", "QQQ", "005930.KS", "^KS11"


def ts(s):
    return int(datetime.strptime(s, "%Y%m%d%H%M").replace(tzinfo=KST).timestamp())


def mins(start, n, px=100.0):
    """start부터 1분봉 n개. 가격은 1분에 1씩 오른다"""
    return [(ts(start) + 60 * i, px + i, px + i + .5, px + i - .5, px + i, 1.0) for i in range(n)]


def raw_fut(start, n):
    out = []
    for t, o, h, l, c, v in mins(start, n):
        d = datetime.fromtimestamp(t, KST)
        out.append({"stck_bsop_date": d.strftime("%Y%m%d"), "stck_cntg_hour": d.strftime("%H%M%S"), "optn_oprc": str(o), "optn_hgpr": str(h), "optn_lwpr": str(l), "optn_prpr": str(c), "cntg_vol": "1"})
    return out[::-1]  # 한투는 최근 것부터 준다


class Kis:
    """부른 자리를 세고, 정해 둔 답을 준다"""
    def __init__(self, answer):
        self.calls, self.answer = [], answer

    def get(self, _path, tr, q):
        self.calls.append((tr, q))
        return self.answer(tr, q), {}


def us_kis(first, last):
    """미국 30분봉: 한국 시간 first~last. 현지는 14시간 뒤 (겨울)"""
    bars, t = [], ts(first)
    while t <= ts(last):
        k, n = datetime.fromtimestamp(t, KST), datetime.fromtimestamp(t, KST) - timedelta(hours=14)
        if n.weekday() < 5:
            bars.append({"kymd": k.strftime("%Y%m%d"), "khms": k.strftime("%H%M%S"), "xymd": n.strftime("%Y%m%d"), "xhms": n.strftime("%H%M%S"), "open": "10", "high": "11", "low": "9", "last": "10", "evol": "3"})
        t += I.BIN
    bars.sort(key=lambda b: b["xymd"] + b["xhms"], reverse=True)

    def answer(_tr, q):
        rest = [b for b in bars if not q["KEYB"] or b["xymd"] + b["xhms"] <= q["KEYB"]]
        return {"output1": {"next": "1" if len(rest) > 120 else ""}, "output2": rest[:120]}
    return Kis(answer)


def kr_kis(days, until="153000"):
    """국내 1분봉: days의 09:00~15:30. 쉬는 날을 물으면 그 앞의 거래일을 준다"""
    def answer(_tr, q):
        ds = max((d for d in days if d <= q["FID_INPUT_DATE_1"]), default=None)
        if not ds:
            return {"output2": []}
        end, out = min(q["FID_INPUT_HOUR_1"], until if ds == days[-1] else "153000"), []
        t = datetime.strptime(ds + "090000", "%Y%m%d%H%M%S")
        while t.strftime("%H%M%S") <= end:
            h = t.strftime("%H%M%S")
            if h <= "151900" or h == "153000":
                out.append({"stck_bsop_date": ds, "stck_cntg_hour": h, "stck_oprc": "100", "stck_hgpr": "101", "stck_lwpr": "99", "stck_prpr": "777" if h == "153000" else "100", "cntg_vol": "1"})
            t += timedelta(minutes=1)
        return {"output2": out[::-1][:120]}
    return Kis(answer)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "m.db")
        self.mock(marketdb, "DB", path)
        self.c = I._db()
        self.addCleanup(self.c.close)
        self.assertEqual(self.c.execute("PRAGMA database_list").fetchone()[2], os.path.realpath(path))  # 진짜 자료를 건드리지 않는다

    def mock(self, obj, name, val):
        m = patch.object(obj, name, val)
        m.start()
        self.addCleanup(m.stop)

    def half(self, sym):
        return self.c.execute("SELECT t,o,h,l,c,v FROM half WHERE sym=? ORDER BY t", (sym,)).fetchall()

    def days(self, sym, step="60"):
        return I.view(self.c, sym)["s"][step]["d"]


class Stitch(Base):
    def test_join(self):  # 겹쳐 받아도 두 번 세지 않는다
        now = ts("202612282300")
        I.stitch(self.c, FUT, mins("202612282000", 60), now)
        I.stitch(self.c, FUT, mins("202612282030", 60, 130), now)
        rows = self.half(FUT)
        self.assertEqual([r[0] for r in rows], [ts("202612282000"), ts("202612282030"), ts("202612282100")])
        self.assertEqual(rows[1][1:], (130, 159.5, 129.5, 159, 30))
        self.assertEqual(self.c.execute("SELECT count(*) FROM min_gap WHERE a>0").fetchone()[0], 0)

    def test_hole(self):  # 못 받은 사이에 걸친 봉은 고가·저가를 모르니 보이지 않는다
        now = ts("202612290300")
        I.stitch(self.c, FUT, mins("202612282000", 70), now)   # 20:00~21:09
        I.stitch(self.c, FUT, mins("202612282240", 80), now)   # 22:40~23:59
        self.assertEqual([d[8:] for d in self.days(FUT, "30")], ["2000", "2030", "2300", "2330"])
        self.assertEqual([d[8:] for d in self.days(FUT)], ["2000", "2300"])

    def test_first_partial(self):  # 처음 받은 봉이 중간부터면 그 봉도 뺀다
        I.stitch(self.c, FUT, mins("202612281941", 100), ts("202612282200"))
        self.assertEqual(self.days(FUT, "30")[0][8:], "2000")

    def test_old_minutes_go(self):  # 1분봉은 며칠만, 30분봉은 남는다. 지운 뒤에도 이어지는지 안다
        I.stitch(self.c, FUT, mins("202612202000", 60), ts("202612202100"))
        I.stitch(self.c, FUT, mins("202612282000", 60), ts("202612282100"))
        self.assertEqual(self.c.execute("SELECT min(t) FROM mins").fetchone()[0], ts("202612282000"))
        self.assertEqual(self.days(FUT, "30"), ["202612202000", "202612202030", "202612282000", "202612282030"])

    def test_keep(self):  # 시세를 받을 때 딸려 온 1분봉
        I.keep({FUT: raw_fut("202612282000", 60)})
        self.assertEqual([r[1:] for r in self.half(FUT)], [(100, 129.5, 99.5, 129, 30), (130, 159.5, 129.5, 159, 30)])
        I.keep({FUT: []})
        I.keep({FUT: [{"stck_bsop_date": "", "optn_prpr": ""}]})
        self.assertEqual(len(self.half(FUT)), 2)


class Fill(Base):
    def test_us(self):
        self.mock(I, "load_json", lambda *_: {US: ["NAS", US]})
        k = us_kis("202611271800", "202612282130")
        I.fill(k, self.c, US)
        self.assertEqual(I._at(self.c, US)[1] not in ("", "끝"), True)
        for _ in range(4):
            I.fill(k, self.c, US)
        rows = self.half(US)
        self.assertEqual(I._at(self.c, US)[1], "끝")
        self.assertEqual((rows[0][0], rows[-1][0]), (ts("202611271800"), ts("202612282130")))
        hours = {(datetime.fromtimestamp(r[0], KST) - timedelta(hours=14)).hour for r in rows}
        self.assertEqual((min(hours), max(hours)), (4, 19), "야간 거래 봉은 쓰지 않는다")
        n = len(k.calls)
        I.fill(k, self.c, US)
        self.assertEqual(len(k.calls), n + 1, "다 받은 뒤에는 한 번만 부른다")
        v = I.view(self.c, US)["s"]["30"]
        self.assertEqual([v["r"][v["d"].index("20261224" + h)] for h in ("2300", "2330")], [0, 1], "미국 본장은 한국 시간 밤 11시 반부터")
        self.assertEqual(I.view(self.c, US)["s"]["60"]["r"][I.view(self.c, US)["s"]["60"]["d"].index("202612242300")], 1)

    def test_us_catch_up(self):  # 며칠 만에 열어도 사이가 비지 않는다
        self.mock(I, "load_json", lambda *_: {US: ["NAS", US]})
        I.fill(us_kis("202612010000", "202612042130"), self.c, US)
        self.c.execute("UPDATE half_at SET back='끝'")
        whole = us_kis("202612010000", "202612282130")
        I.fill(whole, self.c, US)
        got = [r[0] for r in self.half(US)]
        self.assertTrue(all(b - a <= 80 * 3600 for a, b in zip(got, got[1:])) and got[-1] == ts("202612282130"))

    def test_kr(self):
        days = ["20261221", "20261222", "20261223", "20261224", "20261228"]
        now = [datetime(2026, 12, 28, 10, 20, tzinfo=KST)]
        self.mock(I, "now_kst", lambda: now[0])
        self.mock(I.time, "time", lambda: now[0].timestamp())
        k = kr_kis(days, "102000")
        I.fill(k, self.c, KR)
        self.assertEqual(self.half(KR)[-1][0], ts("202612281000"))
        self.assertEqual(sum(1 for r in self.half(KR) if r[0] // 86400 == ts("202612241200") // 86400), 13, "하루는 30분봉 13개")
        last = [r for r in self.half(KR) if r[0] == ts("202612241500")][0]
        self.assertEqual(last[4], 777, "15시 30분 동시호가는 마지막 봉의 종가")
        now[0] = now[0].replace(hour=16, minute=0)
        I.fill(kr_kis(days), self.c, KR)
        self.assertEqual(self.half(KR)[-1][0], ts("202612281500"), "장이 끝난 뒤 마저 받는다")
        k = kr_kis(days)
        I.fill(k, self.c, KR)
        self.assertLessEqual(len(k.calls), 1, "끝난 장은 통째로 다시 받지 않는다")

    def test_index(self):  # 합계 줄(999999)은 봉이 아니다
        row = lambda h, c: {"stck_bsop_date": "20261228", "stck_cntg_hour": h, "bstp_nmix_oprc": "10", "bstp_nmix_hgpr": "12", "bstp_nmix_lwpr": "9", "bstp_nmix_prpr": c, "cntg_vol": "5"}  # noqa: E731
        k = Kis(lambda *_: {"output2": [row("999999", "99"), row("888888", "98"), row("153000", "11.5"), row("150000", "11"), row("143000", "10")]})
        I.fill(k, self.c, IX)
        self.assertEqual([(r[0], r[4]) for r in self.half(IX)], [(ts("202612281430"), 10), (ts("202612281500"), 11.5)])
        self.assertNotIn("r", I.view(self.c, IX)["s"]["30"], "국내에는 미국 본장 표시가 없다")

    def test_unknown(self):
        for bad in ("", "^GSPC'; DROP", "BTC-USD!", "없음"):
            with self.assertRaises(ValueError):
                I.fill(Kis(lambda *_: {}), self.c, bad)


class Screen(Base):
    def setUp(self):
        super().setUp()
        self.fills = []
        self.mock(I, "_broker", lambda: None)

    def test_ask(self):  # 앱이 부르는 길 그대로
        def fill(_k, c, sym):
            self.fills.append(sym)
            I.stitch(c, sym, mins("202612271000", 1800), ts("202612281700"))
            I._mark(c, sym)
        self.mock(I, "fill", fill)
        r = admin.handle({"op": "intra", "sym": FUT})
        self.assertTrue(r["ok"], r)
        got = r["intra"]
        self.assertEqual((got["sym"], got["delay"], got["error"], got["more"]), (FUT, 10, "", False))
        half, hour = got["s"]["30"], got["s"]["60"]
        self.assertEqual((len(half["d"]), len(hour["d"]), half["m"], hour["m"]), (60, 30, 30, 60))
        for C in (half, hour):
            n = len(C["d"])
            self.assertEqual([len(C[k]) for k in ("o", "h", "l", "c", "v", "t", "k", "m20", "m120", "r")], [n] * 10)
            self.assertEqual((len(C["a"]), len(C["b"])), (n + 26, n + 26), "구름은 26봉 앞까지")
        self.assertEqual(hour["o"][0], half["o"][0])
        self.assertEqual(hour["c"][0], half["c"][1])
        admin.handle({"op": "intra", "sym": FUT})
        self.assertEqual(self.fills, [FUT], "방금 받았으면 다시 부르지 않는다")

    def test_fail(self):  # 못 받으면 받아 둔 것과 까닭을 함께 준다
        def boom(*_):
            raise RuntimeError("한투가 답하지 않아요")
        self.mock(I, "fill", boom)
        r = I.handle({"sym": FUT})
        self.assertEqual((r["ok"], r["error"]), (False, "한투가 답하지 않아요"))
        I.stitch(self.c, FUT, mins("202612271000", 120), ts("202612281700"))
        self.c.commit()
        r = I.handle({"sym": FUT})
        self.assertTrue(r["ok"] and r["intra"]["error"] == "한투가 답하지 않아요" and len(r["intra"]["s"]["30"]["d"]) == 4)

    def test_collect(self):
        self.mock(I, "settings", lambda: {"source_kis": True, "kis_interval": .1})
        self.mock(kis, "credentials", lambda: ("k", "s", ""))

        def fill(_k, c, sym):
            self.fills.append(sym)
            if sym == IX:
                raise RuntimeError("쉼")
            I._mark(c, sym)
        self.mock(I, "fill", fill)
        self.assertEqual(I.collect(lambda: False), "")
        self.assertEqual(self.fills, [])
        self.assertIn("^KS11 쉼", I.collect())
        I.collect()
        self.assertEqual(self.fills, [FUT, IX, IX], "하나가 실패해도 나머지는 남고, 방금 받은 것은 건너뛴다")


class Today(Base):
    """일봉 끝에 흐리게 얹는 오늘 봉"""
    def setUp(self):
        super().setUp()
        self.asked = []
        self.mock(I, "_broker", lambda: "한투")

    def at(self, sym, when):
        r = admin.handle({"op": "today", "sym": sym}) if when is None else I.today({"sym": sym}, datetime.strptime(when, "%Y%m%d%H%M").replace(tzinfo=KST))
        self.assertTrue(r["ok"], r)
        return r["today"]

    def pages(self, days):
        def page(_k, sym, _end):
            self.asked.append(sym)
            return {d: (10, 12, 9, 11, 5) for d in days}
        self.mock(I.viewsig, "page", page)

    def test_futures(self):
        self.pages(["20261223", "20261224", "20261228"])
        got = self.at(FUT, "202612282147")
        self.assertEqual(got, {"sym": FUT, "d": "20261228", "prev": "20261224", "o": 10, "h": 12, "l": 9, "c": 11, "v": 5, "live": True, "delay": 10, "upto": "202612282137"})
        self.assertIsNone(self.at(FUT, "202612290730"), "굳은 봉은 얹지 않는다")

    def test_korea(self):
        self.pages(["20261224", "20261228"])
        self.assertEqual([(self.at(s, "202612281000") or {}).get("live") for s in (IX, KR)], [True, True])
        self.assertIs(self.at(IX, "202612281540")["live"], False)
        n = len(self.asked)
        self.assertEqual([self.at(IX, t) for t in ("202612280859", "202612281600", "202612271100")], [None] * 3)
        self.assertEqual(len(self.asked), n, "장이 없을 때는 한투를 부르지 않는다")
        self.assertIsNone(self.at(IX, "202612291000"), "쉬는 날에는 전날 봉이 마지막이다")

    def test_us(self):  # 본장에서 거래된 것만 합친다
        put = lambda t, h: self.c.execute("INSERT INTO half VALUES (?,?,10,?,9,10.5,3)", (US, ts(t), h))  # noqa: E731
        for t, h in (("202612232330", 11), ("202612242200", 99), ("202612242330", 11), ("202612250000", 13), ("202612250600", 88), ("202612281900", 77)):
            put(t, h)
        self.c.commit()
        self.mock(I, "fill", lambda *_: self.asked.append(US))
        got = self.at(US, "202612250030")
        self.assertEqual({k: got[k] for k in ("d", "prev", "o", "h", "l", "c", "v", "live")}, {"d": "20261224", "prev": "20261223", "o": 10, "h": 13, "l": 9, "c": 10.5, "v": None, "live": True})
        self.assertIs(self.at(US, "202612250630")["live"], False)
        n = len(self.asked)
        self.assertEqual([self.at(US, t) for t in ("202612282200", "202612250730", "202612271200")], [None] * 3, "본장 전, 굳은 뒤, 주말")
        self.assertEqual(len(self.asked), n)
        self.assertIsNone(self.at(US, "202612260030"), "미국이 쉬는 날")

    def test_bad(self):
        self.assertFalse(admin.handle({"op": "today", "sym": "BTC!"})["ok"])

        def boom(*_):
            raise RuntimeError("한투가 답하지 않아요")
        self.mock(I.viewsig, "page", boom)
        self.assertEqual(I.today({"sym": FUT})["error"], "한투가 답하지 않아요")


if __name__ == "__main__":
    unittest.main()
