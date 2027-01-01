#!/usr/bin/env python3
"""자막은 번역본이 아니라 원본 하나만 받는지 (scripts/fetch_youtube.py). 인터넷은 쓰지 않는다: python3 scripts/test_transcript.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_youtube as yt  # noqa: E402

VTT = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n%s\n"


def info(auto=(), manual=(), spoken=(), language=None):
    return {"id": "video000001", "automatic_captions": {k: [] for k in auto}, "subtitles": {k: [] for k in manual}, "language": language,
            "formats": [{"language": k, "language_preference": n} for k, n in spoken]}


class Pick(unittest.TestCase):
    def test_pick(self):
        dubs = ["ko", "en", "es", "en-orig", "es-orig", "de-orig"]
        for want, got in (
                ((True, "ko-orig", "ko"), info(["ko", "en", "ko-orig"], language="ko")),  # 한국 영상
                ((True, "en-orig", "en"), info(dubs, spoken=[("en-US", 10), ("es-US", -1), ("de-DE", -1)], language="en")),  # 영어 영상 + 더빙
                ((True, "ko-orig", "ko"), info(["ko", "en", "ko-orig", "en-orig"], spoken=[("ko", 10), ("en-US", 5)], language="en")),  # 한국 영상 + 더빙
                ((True, "en-orig", "en"), info(["ko", "ko-orig", "en-orig"], spoken=[("en-US", 10), ("ko", -1)])),  # 한국어 더빙보다 원래 말
                ((False, "ko", "ko"), info(dubs, ["en", "ko"], [("en", 10)])),  # 사람이 넣은 한국어가 먼저
                ((False, "en-US", "en"), info(dubs, ["en-US", "fr"], [("en-US", 10)])),
                ((True, "ja-orig", "ja"), info(["ko", "en", "ja-orig"], spoken=[("ja", 10)])),
                ((True, "en-orig", "en"), info(["de-orig", "en-orig"])),  # 원래 언어를 모를 때
                ((False, "fr", "fr"), info([], ["live_chat", "fr"], [("en", 10)])),
                (None, info(["ko", "en"], ["live_chat"])),  # 번역본뿐이면 받지 않는다
                (None, {"id": "x"})):
            self.assertEqual(yt.pick_track(got), want)


class Fetch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.calls, self.info, self.text, self.fail = [], info(["ko", "en", "en-orig"], spoken=[("en", 10)]), "hello", {}
        yt._rate_limited[0] = False
        self.addCleanup(yt._rate_limited.__setitem__, 0, False)
        for m in (mock.patch.object(yt.subprocess, "run", self.run_cmd), mock.patch.object(yt.time, "sleep"), mock.patch.object(yt, "cookie_browser", return_value=""),
                  mock.patch.object(yt, "DATA_DIR", t.name), mock.patch.object(yt, "_log_version"), mock.patch("builtins.print")):
            m.start()
            self.addCleanup(m.stop)

    def run_cmd(self, cmd, **kw):
        step = "list" if "-J" in cmd else "get"
        self.calls.append(step)
        errs = self.fail.get(step) or []
        if errs:
            return subprocess.CompletedProcess(cmd, 1, b"", errs.pop(0).encode())
        if step == "list":
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.info).encode(), b"")
        self.langs = cmd[cmd.index("--sub-langs") + 1]
        self.auto = "--write-auto-subs" in cmd and "--write-subs" not in cmd
        with open(cmd[cmd.index("-o") + 1].replace("%(id)s.%(ext)s", "video000001.x.vtt"), "w", encoding="utf-8") as f:
            f.write(VTT % self.text)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def test_one_request(self):
        self.assertEqual(yt.fetch_transcript("yt", "video000001"), ("hello", "en"))
        self.assertEqual((self.calls, self.auto, yt.last_status[0]), (["list", "get"], True, "ok"))
        self.assertRegex("en-orig", self.langs)
        self.assertNotRegex("en", self.langs)

    def test_none(self):  # 자막이 정말 없을 때만 none (다시 시도 횟수를 센다)
        self.info = info(["ko", "en"])
        self.assertEqual(yt.fetch_transcript("yt", "video000001"), ("", ""))
        self.assertEqual((self.calls, yt.last_status[0]), (["list"], "none"))

    def test_429(self):
        self.fail = {"get": ["HTTP Error 429: Too Many Requests"]}  # 한 번은 기다렸다 다시
        self.assertEqual(yt.fetch_transcript("yt", "video000001")[0], "hello")
        self.assertFalse(yt._rate_limited[0])
        self.fail = {"get": ["HTTP Error 429"] * 2}
        self.assertEqual(yt.fetch_transcript("yt", "video000001"), ("", ""))
        self.assertEqual(yt.last_status[0], "limited")
        self.calls = []
        yt.fetch_transcript("yt", "video000002")  # 남은 영상은 묻지 않는다
        self.assertEqual((self.calls, yt.last_status[0]), ([], "limited"))

    def test_other_error(self):
        self.fail = {"list": ["ERROR: Private video"]}
        self.assertEqual(yt.fetch_transcript("yt", "video000001"), ("", ""))
        self.assertEqual((self.calls, yt.last_status[0]), (["list"], "error"))

    def test_length(self):  # 영어는 글자가 더 들어서 두 배까지
        self.text = "a" * (yt.MAX_TRANSCRIPT * 3)
        self.assertEqual(len(yt.fetch_transcript("yt", "video000001")[0]), yt.MAX_TRANSCRIPT * 2)
        self.info = info(["ko-orig"], language="ko")
        self.assertEqual(len(yt.fetch_transcript("yt", "video000001")[0]), yt.MAX_TRANSCRIPT)


if __name__ == "__main__":
    unittest.main()
