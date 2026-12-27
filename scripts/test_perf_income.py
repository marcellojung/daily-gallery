"""기존 내 성과 DB와 새 기록의 미입력·0원 구분."""
import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

import db
import perf


class IncomeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mock = patch.object(db, "DB_PATH", os.path.join(tmp.name, "gallery.db"))
        mock.start()
        self.addCleanup(mock.stop)
        with closing(sqlite3.connect(db.DB_PATH)) as c, c:
            c.executescript(perf.SCHEMA)
            c.execute("INSERT INTO perf_month(ym,realized,dividend,updated_at) VALUES ('2025-01',-100,0,'')")

    def test_preserve(self):
        before = perf.handle({})["extra"]["2025-01"]
        self.assertEqual((before["realized"], before["dividend"]), (-100, None))
        r = perf.month_save(dict(ym="2025-01", realized="-100", dividend=0))
        self.assertEqual(r["extra"]["2025-01"]["dividend"], 0)
        self.assertEqual(r["earn"][0]["sum"], -100)
        self.assertEqual(perf.handle({})["extra"]["2025-01"]["dividend"], 0)

    def test_partial(self):
        req = dict(ym="2025-02", realized="0", dividend="  ")
        self.assertEqual(perf.month_save(req)["extra"]["2025-02"], dict(realized=0, dividend=None, memo=""))
        req.update(realized="", dividend="1,000")
        self.assertEqual(perf.month_save(req)["extra"]["2025-02"], dict(realized=None, dividend=1000, memo=""))
        with self.assertRaises(perf.PerfError):
            perf.month_save(dict(req, dividend="-1"))
        self.assertEqual(perf.handle({})["extra"]["2025-02"]["dividend"], 1000)


if __name__ == "__main__":
    unittest.main()
