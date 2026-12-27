"""순자산·자산 비중 저장 시험 (임시 DB로): python3 scripts/test_networth.py"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import networth as n  # noqa: E402
import perf  # noqa: E402

YM = perf.now_kst().strftime("%Y-%m")


class NetWorth(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = mock.patch.object(db, "DB_PATH", os.path.join(t.name, "g.db"))
        p.start()
        self.addCleanup(p.stop)

    def ask(self, sub, **a):
        return perf.handle(dict(a, sub=sub))

    def test_items(self):
        r = self.ask("nw-item", ym="2026-10", name=" 우리  집 ", grp="home", value="500,000,000")
        i = r["nw"]["items"][0]
        self.assertEqual((i["name"], i["vals"]), ("우리 집", [["2026-10", 500000000]]))
        r = self.ask("nw-item", id=i["id"], ym="2026-11", value="0")
        self.assertEqual(r["nw"]["items"][0]["vals"], [["2026-10", 500000000], ["2026-11", 0]])
        for bad in (dict(ym=YM, name="우리 집", grp="home", value=1), dict(ym=YM, name="x", grp="?", value=1), dict(ym="2999-01", name="x", grp="cash", value=1),
                    dict(ym=YM, name="x", grp="cash", value=""), dict(ym=YM, name="x", grp="cash", value="-5"), dict(ym=YM, id=99, value=1)):
            self.assertFalse(self.ask("nw-item", **bad)["ok"], bad)
        self.assertEqual(self.ask("nw-del", id=i["id"])["nw"]["items"], [])

    def test_target(self):
        self.assertIn("100%", self.ask("nw-target", target={"국내주식": 50, "채권": 40})["error"])
        self.assertFalse(self.ask("nw-target", target={"없는 것": 100})["ok"])
        self.assertFalse(self.ask("nw-target", target={"채권": "많이"})["ok"])
        self.assertEqual(self.ask("nw-target", target={"국내주식": "33.3", "채권": 33.3, "현금": 33.4, "기타": 0})["nw"]["target"], {"국내주식": 33.3, "채권": 33.3, "현금": 33.4})
        self.assertIsNone(self.ask("nw-target", target={})["nw"]["target"])

    def test_class(self):
        self.ask("hold", ym=YM, broker="증권", name="KODEX 미국채10년", value=100)
        self.assertEqual(self.ask("view")["nw"]["cls"], {"KODEX 미국채10년": ["채권", 0]})
        self.assertEqual(self.ask("nw-cls", name="KODEX 미국채10년", cls="기타")["nw"]["cls"], {"KODEX 미국채10년": ["기타", 1]})
        self.assertEqual(self.ask("nw-cls", name="KODEX 미국채10년", cls="채권")["nw"]["cls"], {"KODEX 미국채10년": ["채권", 0]})
        self.assertFalse(self.ask("nw-cls", name="KODEX 미국채10년", cls="?")["ok"])

    def test_total_row_is_hidden(self):
        self.ask("hold", ym=YM, broker="증권", name="총 29개", value=0)
        self.ask("hold", ym=YM, broker="증권", name="총합 펀드", value=5)
        self.assertEqual([h["name"] for h in self.ask("view")["holds"]], ["총합 펀드"])

    def test_guess(self):
        with mock.patch.object(n, "_known", lambda: {"kr": {"삼성전자", "LS", "현대차"}, "us": {"서클인터넷그룹"}}):
            for name, want in (("삼성전자우", "국내주식"), ("현대차2우B", "국내주식"), ("LS", "국내주식"), ("서클 인터넷 그룹", "해외주식"), ("NVIDIA", "해외주식"), ("KODEX 반도체", "국내주식"),
                               ("TIGER 미국S&P500", "해외주식"), ("TIGER KRX금현물", "금·원자재"), ("골드만삭스", "기타"), ("키움증권 예수금", "현금"), ("PROSHARES BITCOIN", "가상자산")):
                self.assertEqual(n.guess(name), want, name)


if __name__ == "__main__":
    unittest.main()
