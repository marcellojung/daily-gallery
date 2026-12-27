"""폰에서 체크한 할 일을 플래너 문서에 합치기"""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import db


class LeavePatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, val in (("DB_PATH", os.path.join(tmp.name, "t.db")), ("ensure_dirs", lambda: None)):
            m = patch.object(db, name, val)
            m.start()
            self.addCleanup(m.stop)
        self.c = db.connect()
        self.addCleanup(self.c.close)

    def doc(self, i):
        return json.loads(self.c.execute("SELECT data FROM leave_docs WHERE id = ?", (i,)).fetchone()[0])

    def test_patch(self):
        future = 9999999999999
        db.leave_op(self.c, {"id": "t_a", "data": {"text": "장보기", "due": "2026-12-28", "_t": future}})
        db.leave_op(self.c, {"id": "t_a", "patch": {"done": True, "doneAt": "2026-12-28"}})
        self.assertEqual(self.doc("t_a"), {"text": "장보기", "due": "2026-12-28", "_t": future + 1, "done": True, "doneAt": "2026-12-28"})
        with self.assertRaises(ValueError):
            db.leave_op(self.c, {"id": "t_none", "patch": {"done": True}})
        with self.assertRaises(ValueError):
            db.leave_op(self.c, {"id": "t_a"})


if __name__ == "__main__":
    unittest.main()
