import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

import db


class ReminderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, val in [('DB_PATH', os.path.join(tmp.name, 'test.db')), ('ensure_dirs', lambda: None)]:
            m = patch.object(db, name, val)
            m.start()
            self.addCleanup(m.stop)
        with closing(sqlite3.connect(db.DB_PATH)) as old, old:
            old.executescript(db.SCHEMA)
            old.execute("INSERT INTO notes (text) VALUES ('기존 메모')")
        self.c = db.connect()
        self.addCleanup(self.c.close)
        self.c.commit()

    def change(self, **fields):
        with self.c:
            return db.note_op(self.c, dict(op='update', id=1, **fields))['note']

    def test_schedule(self):
        def run(day, ok=True, hour=9):
            return db.notify_reminders(datetime(2026, 12, day, hour), lambda _, go: ok and go == '#ideas')
        self.assertEqual(self.change(remind_on='2026-12-10')['text'], '기존 메모')
        self.assertEqual(run(9), 0)
        self.assertEqual(run(10, hour=7), 0)
        self.assertEqual(run(10, False), 0)
        self.assertEqual(run(11), 1)
        self.change(text='수정', remind_on='2026-12-10')
        self.assertEqual(run(12), 0)
        self.change(remind_on='2026-12-14', status='done')
        self.assertEqual(run(14), 0)
        self.change(status='open')
        self.assertEqual(run(15), 1)
        self.change(remind_on='')
        self.assertEqual(run(16), 0)

    def test_add(self):
        for bad in ['2026-02-30', '20260203', None, 0]:
            with self.assertRaisesRegex(ValueError, '다시 볼 날짜'):
                self.change(remind_on=bad)
        with self.c:
            n = db.note_op(self.c, dict(op='add', text='메모', remind_on='2026-12-01'))['note']
        self.assertEqual(n['remind_on'], '2026-12-01')


if __name__ == '__main__':
    unittest.main()
