"""매매 신호 성적표 시험 (인터넷·DB 파일 없이): python3 scripts/test_tradesig.py"""
import os
import random
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tradesig as t  # noqa: E402


def bars(closes, vol=1000.0):
    d0 = datetime(2024, 1, 1)
    return [{"d": (d0 + timedelta(days=i)).strftime("%Y%m%d"), "o": c, "h": c * 1.01, "l": c * .99, "c": c, "v": vol} for i, c in enumerate(closes)]


def walk(n, seed):
    r, out = random.Random(seed), [100.0]
    for _ in range(n - 1):
        out.append(out[-1] * (1 + r.gauss(0, .025)))
    return bars(out)


class Score(unittest.TestCase):
    def test_window_is_enough(self):
        """최근 NEED일만 봐도 전체를 볼 때와 신호가 같다"""
        hits = 0
        for seed in range(6):
            rows = walk(400, seed)
            for i in range(t.NEED, len(rows) + 1):
                a, b = t.evaluate(rows[:i]), t.evaluate(rows[i - t.NEED:i])
                self.assertEqual([x["code"] for x in a], [x["code"] for x in b])
                hits += len(a)
        self.assertGreater(hits, 10)

    def test_counts_by_hand(self):
        """신호가 난 날과 그 뒤 종가를 직접 세어 본 것과 같다"""
        rows = walk(500, 3)
        got = t.score(rows)
        for code in t.STRATEGIES:
            days = [i for i in range(t.NEED - 1, len(rows)) if any(g["code"] == code for g in t.evaluate(rows[:i + 1]))]
            self.assertEqual(got["sig"][code]["n"], len(days))
            for h in t.HOLD:
                rs = [(rows[i + h]["c"] / rows[i]["c"] - 1) * 100 for i in days if i + h < len(rows)]
                n, total, up = got["sig"][code][str(h)]
                self.assertEqual((n, up), (len(rs), sum(r > 0 for r in rs)))
                self.assertAlmostEqual(total, sum(rs), places=2)
        self.assertEqual(got["base"]["n"], len(rows) - t.NEED + 1)
        self.assertEqual(got["base"]["20"][0], len(rows) - t.NEED + 1 - 20)

    def test_steady_rise(self):
        """매일 1%씩 오르면 아무 날에 사도 5일 뒤 5.1%"""
        b = t.score(bars([100 * 1.01 ** i for i in range(200)]))["base"]
        self.assertAlmostEqual(b["5"][1] / b["5"][0], (1.01 ** 5 - 1) * 100, places=3)
        self.assertEqual(b["5"][0], b["5"][2])

    def test_short(self):
        self.assertIsNone(t.score(bars([100] * (t.NEED + 4))))


class Backfill(unittest.TestCase):
    def setUp(self):
        self.path = "file:tradesig-test?mode=memory&cache=shared"
        self.keep = sqlite3.connect(self.path, uri=True)
        self.keep.executescript("DROP TABLE IF EXISTS sig_bars; DROP TABLE IF EXISTS sig_at; DROP TABLE IF EXISTS sig_hist;" + t.SCHEMA)
        self.keep.execute("INSERT INTO sig_at VALUES ('KRW-X', 0, '', 0, 1)")
        self.keep.execute("INSERT INTO sig_bars VALUES ('KRW-X','20260101',1,1,1,1,1)")
        self.keep.commit()
        p = mock.patch.object(t, "_db", lambda: sqlite3.connect(self.path, uri=True))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.keep.close)

    def run_with(self, page):
        with mock.patch.object(t, "_page_coin", lambda curl, s, end: page(end)):
            return t.backfill(None, None, {}, ["KRW-X"])

    def days(self):
        return [r[0] for r in self.keep.execute("SELECT d FROM sig_bars ORDER BY d")]

    def test_goes_back_until_nothing_older(self):
        first = datetime(2025, 11, 1)

        def page(end):
            end = end.replace(tzinfo=None)
            return [((end - timedelta(days=i)).strftime("%Y%m%d"), 2, 2, 2, 2, 2) for i in range(20) if end - timedelta(days=i) >= first]
        got, bad = self.run_with(page)
        self.assertEqual((got, bad), (61, {}))
        self.assertEqual((self.days()[0], len(self.days())), ("20251101", 62))
        self.assertEqual(self.keep.execute("SELECT c FROM sig_bars WHERE d='20260101'").fetchone()[0], 1)  # 이미 있던 봉은 그대로
        self.assertEqual(self.keep.execute("SELECT done FROM sig_hist").fetchone()[0], 1)
        self.assertEqual(self.run_with(lambda end: self.fail("다 받았으면 다시 부르지 않는다"))[0], 0)

    def test_error_waits(self):
        def boom(end):
            raise RuntimeError("HTTP 429")
        self.assertEqual(self.run_with(boom), (0, {"KRW-X": "HTTP 429"}))
        self.assertEqual(self.run_with(lambda end: self.fail("30분은 쉰다")), (0, {}))
        self.assertEqual(self.days(), ["20260101"])


if __name__ == "__main__":
    unittest.main()
