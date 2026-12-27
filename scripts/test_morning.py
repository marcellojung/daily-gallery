"""내 종목 브리핑 시험: python3 scripts/test_morning.py"""
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import morning as m  # noqa: E402
from common import KST  # noqa: E402


def row(**k):
    return m.pick(dict({"s": "MU", "n": "마이크론", "mk": "us", "chp": 0.5, "d": "20261224"}, **k))


def vid(i, ideas=()):
    return ({"id": i, "title": "제목 " + i, "one_liner": "한줄 " + i, "channel": "채널"}, list(ideas))


class Pick(unittest.TestCase):
    def test_quiet(self):
        self.assertEqual((row()["score"], row()["notes"]), (0, []))

    def test_move_by_market(self):
        self.assertTrue(row(chp=-3.1)["big"])
        self.assertFalse(row(chp=4.0, mk="cr")["big"])
        self.assertFalse(row(chp=8.0, fresh=False)["big"])  # 지난 브리핑에서 이미 본 장
        self.assertFalse(row(chp=None)["big"])

    def test_notes(self):
        r = row(signals=["구름 진입"], alerts=["목표가까지 1.0%"], disc=[{"t": "공시%d" % i, "no": str(i)} for i in range(5)], videos=[vid("a"), vid("b", ["마이크론 확인"]), vid("c")])
        self.assertEqual([n["k"] for n in r["notes"]], ["sig", "alert", "disc", "disc", "disc", "more", "video", "video", "more"])
        self.assertEqual([n["t"] for n in r["notes"] if n["k"] == "video"], ["마이크론 확인", "한줄 a"])  # 아이디어에 나온 것이 먼저
        self.assertEqual([n["t"] for n in r["notes"] if n["k"] == "more"], ["공시 2건 더", "요약 1건 더"])

    def test_headline(self):
        rows = [row(n="가", chp=3.2), row(n="나", chp=-5), row(n="다", chp=4), row(n="라", chp=3.1), row(n="마", videos=[vid("a")], signals=["구름 진입"])]
        self.assertEqual(m.headline(rows), "나 −5.0%, 다 +4.0%, 가 +3.2% 외 1종목 · 새 신호 1건 · 다룬 요약 1건")
        self.assertEqual(m.headline([row()]), "밤사이 눈에 띄는 일이 없었어요")

    def test_alerts(self):
        rules = [{"s": "MU", "k": "target", "v": 102, "hit": None}, {"s": "MU", "k": "stop", "v": 80, "hit": None}, {"s": "MU", "k": "buy", "v": 99, "hit": "2026-12-25T03:00:00+09:00"}, {"s": "X", "k": "buy", "v": 100, "hit": None}]
        self.assertEqual(m._alerts("MU", 100, rules, "2026-12-24T08:00:00+09:00"), ["목표가까지 2.0%", "매수 희망가 도달"])
        self.assertEqual(m._alerts("MU", 100, rules, "2026-12-25T08:00:00+09:00"), ["목표가까지 2.0%"])


class Due(unittest.TestCase):
    def check(self, hour, collected, made="2026-12-24", on=True):
        with mock.patch.object(m, "load_json", lambda *a: {"date": made}), mock.patch.object(m.common, "settings", lambda: {"morning_brief": on}):
            return m.due(datetime(2026, 12, 25, hour, 5, tzinfo=KST), collected)

    def test_due(self):
        self.assertTrue(self.check(8, True))
        self.assertFalse(self.check(8, False))   # 아침 수집을 기다림
        self.assertTrue(self.check(10, False))   # 그래도 10시에는 만든다
        self.assertFalse(self.check(6, True))
        self.assertFalse(self.check(9, True, made="2026-12-25"))
        self.assertFalse(self.check(9, True, on=False))

    def test_waits_for_todays_first_slot(self):
        import update
        with mock.patch.object(update, "update_slots", lambda: [(8, 0), (16, 30)]), mock.patch.object(update, "load_json", lambda *a: self.last):
            self.last = {"last_success_at": "2026-12-24T16:31:00+09:00"}  # 어제 저녁 몫만 끝남
            self.assertFalse(update.morning_done(datetime(2026, 12, 25, 7, 30, tzinfo=KST)))
            self.assertFalse(update.morning_done(datetime(2026, 12, 25, 8, 30, tzinfo=KST)))
            self.last = {"last_success_at": "2026-12-25T08:01:00+09:00"}
            self.assertTrue(update.morning_done(datetime(2026, 12, 25, 8, 30, tzinfo=KST)))

    def test_offline(self):
        with mock.patch.object(m, "due", lambda *a: True), mock.patch.object(m, "make", side_effect=AssertionError):
            self.assertEqual(m.run_if_due(True, lambda: False), "")


if __name__ == "__main__":
    unittest.main()
