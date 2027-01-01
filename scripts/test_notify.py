#!/usr/bin/env python3
"""맥 알림을 앱 이름으로 보내는지 (scripts/osdep.py의 notify). 진짜 알림은 띄우지 않는다: python3 scripts/test_notify.py"""
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import osdep  # noqa: E402


@unittest.skipIf(osdep.WIN, "맥에서만")
class Notify(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.script, run = t.name, [], subprocess.run

        def fake(cmd, **kw):
            if cmd[0] != "/usr/bin/osascript":
                return run(cmd, **kw)
            self.script.append(cmd[-2:])
            return subprocess.CompletedProcess(cmd, 0)
        for m in (mock.patch.object(osdep.subprocess, "run", fake), mock.patch.object(osdep, "MAC_APPS", [os.path.join(t.name, n) for n in ("a", "b")])):
            m.start()
            self.addCleanup(m.stop)

    def app(self, name, code, knows=True):
        """받은 것을 got에 적고 code로 끝나는 가짜 앱"""
        os.makedirs(os.path.join(self.dir, name, "MacOS"))
        with open(os.path.join(self.dir, name, "Info.plist"), "wb") as f:
            plistlib.dump({"DGNotify": True} if knows else {}, f)
        exe = os.path.join(self.dir, name, "MacOS", "DailyGallery")
        with open(exe, "w") as f:
            f.write('#!/bin/sh\necho "$1" > "%s/got.%s"\ncat >> "%s/got.%s"\nexit %d\n' % (self.dir, name, self.dir, name, code))
        os.chmod(exe, 0o755)

    def got(self, name):
        try:
            with open(os.path.join(self.dir, "got." + name), encoding="utf-8") as f:
                arg, body = f.read().split("\n", 1)
        except FileNotFoundError:
            return None
        self.assertEqual(arg, "--notify")
        return json.loads(body)

    def test_app(self):
        self.app("a", 0)
        self.assertEqual(osdep.notify('지금 "9만" $(x)', "목표가 도달", "005930.KS"), "app")
        self.assertEqual(self.got("a"), {"title": "목표가 도달", "text": '지금 "9만" $(x)', "go": "005930.KS"})
        self.assertEqual(self.script, [])

    def test_not_asked_yet(self):  # 허용하기 전에는 예전 방법으로라도 알린다
        self.app("a", 3)
        self.assertEqual(osdep.notify("글", "제목"), "script")
        self.assertEqual(self.script, [["글", "제목"]])

    def test_denied(self):  # 꺼 둔 사람에게 다른 이름으로 보내지 않는다
        self.app("a", 4)
        self.assertEqual((osdep.notify("글", "제목"), self.script), ("", []))

    def test_old_app(self):  # 예전 앱을 부르면 창이 하나 더 열린다
        self.app("a", 0, knows=False)
        self.assertEqual((osdep.notify("글", "제목"), self.got("a")), ("script", None))
        self.app("b", 0)
        self.assertEqual((osdep.notify("글", "제목"), self.got("a"), self.got("b")["go"]), ("app", None, ""))

    def test_no_app(self):
        self.assertEqual(osdep.notify("글", "제목"), "script")

    def test_go_to(self):
        self.assertEqual(common.go_to(["AAPL", "AAPL"]), "AAPL")
        self.assertEqual(common.go_to(["AAPL", "TSLA"]), "#invest/all")


if __name__ == "__main__":
    unittest.main()
