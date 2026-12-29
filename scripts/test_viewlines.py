"""'신호' 차트에 그은 선 저장 시험 (임시 DB로): python3 scripts/test_viewlines.py"""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import admin  # noqa: E402
import db  # noqa: E402
import viewlines as V  # noqa: E402

TREND = {"id": "a1", "t": "l", "a": ["20260702", 9093.5], "b": ["20261002", 7633.04], "n": 62, "x": 1}
FLAT = {"id": "b2", "t": "h", "a": ["20261112", 5458.84]}


class Lines(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.js = os.path.join(tmp.name, "view-lines.js")
        for obj, name, val in ((db, "DB_PATH", os.path.join(tmp.name, "t.db")), (db, "ensure_dirs", lambda: None), (V, "OUT_JS", self.js)):
            m = patch.object(obj, name, val)
            m.start()
            self.addCleanup(m.stop)

    def put(self, sym, lines):  # 앱이 부르는 길 그대로
        return admin.handle({"op": "lines", "sym": sym, "lines": lines})

    def page(self):
        with open(self.js, encoding="utf-8") as f:
            return json.loads(f.read()[len("window.VIEW_LINES = "):].rstrip().rstrip(";"))

    def test_save(self):
        self.assertEqual(self.put("^KS11", [TREND, FLAT]), {"ok": True, "n": 2})
        self.assertTrue(self.put("NQ=F", [FLAT])["ok"])
        self.assertEqual(self.page(), {"^KS11": [TREND, FLAT], "NQ=F": [FLAT]})
        self.put("^KS11", [FLAT])  # 통째로 바꾼다. 다른 종목은 그대로
        self.assertEqual(self.page(), {"^KS11": [FLAT], "NQ=F": [FLAT]})
        self.put("^KS11", [])
        self.assertEqual(self.page(), {"NQ=F": [FLAT]})

    def test_bad(self):  # 하나라도 틀리면 있던 선은 그대로 둔다
        self.put("^KS11", [FLAT])
        nan, was = float("nan"), self.page()
        for bad in (dict(TREND, t="z"), dict(TREND, id="<b>"), dict(TREND, a=["20260231", 1]), dict(TREND, a=["20261101", 1]), dict(TREND, n=-1), dict(TREND, b=None),
                    dict(FLAT, a=["20261112", nan]), dict(FLAT, a=["20261112", "5"]), dict(FLAT, a=["2026111", 5]), {}, None):
            self.assertFalse(self.put("^KS11", [TREND, bad])["ok"], bad)
        self.assertFalse(self.put("'; DROP", [FLAT])["ok"])
        self.assertIn("100개", self.put("^KS11", [FLAT] * 101)["error"])
        self.assertEqual(self.page(), was)

    def test_step(self):  # 30분·1시간 봉에 그은 선: 시각까지 적고, 추세선은 어느 봉에 그었는지(f)도 적는다
        half = dict(TREND, a=["202612230830", 680.2], b=["202612250130", 672.1], f=30)
        flat = dict(FLAT, a=["202612230830", 680.2])
        self.assertTrue(self.put("QQQ", [half, flat, TREND])["ok"])
        self.assertEqual(self.page(), {"QQQ": [half, flat, TREND]})
        for bad in (dict(half, f=15), dict(half, f="30"), dict(half, b=["20261225", 1]), dict(half, b=["202612252530", 1]), dict(half, b=["202612220130", 1]), {k: v for k, v in half.items() if k != "f"}):
            self.assertFalse(self.put("QQQ", [bad])["ok"], bad)

    def test_extra_keys_dropped(self):
        self.put("^KS11", [dict(FLAT, evil="x")])
        self.assertEqual(self.page(), {"^KS11": [FLAT]})


if __name__ == "__main__":
    unittest.main()
