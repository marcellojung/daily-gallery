"""모닝브리핑 읽기 시험 (인터넷·Claude 없이): python3 scripts/test_briefing.py"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import briefing as B  # noqa: E402
from common import KST  # noqa: E402

SRC = "[0:00] 박스 하단까지 왔습니다 여기서는 기다립니다"
GOOD = {m: {"views": [{"k": "box", "lean": 1, "main": True, "saw": "", "think": "", "quote": "박스 하단까지 왔습니다"}], "stance": 1, "next": None, "act": "", "flip": None} for m in ("us", "kr")}
GOOD["stocks"] = [{"name": "가", "lean": 0, "k": ["box"], "quote": "자막에 없는 말입니다"}]
FEED = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">%s</feed>"""
ENTRY = "<entry><yt:videoId>%s</yt:videoId><title>%s</title><published>%s</published></entry>"
CALC = {"us": {"side": "FLAT", "score": 3, "bar": "20261228", "rules": "20261228"}, "kr": {"side": "LONG", "score": 20, "bar": "20261228", "rules": "20261228"}}


def at(d, h=7, mi=10):
    return datetime(2026, 12, d, h, mi, tzinfo=KST)


class Parse(unittest.TestCase):
    def test_good(self):
        j = B.parse("```json\n%s\n```" % json.dumps(GOOD, ensure_ascii=False), SRC)
        self.assertTrue(j["us"]["views"][0]["ok"])
        self.assertFalse(j["stocks"][0]["ok"])  # 자막에 없는 인용은 표시해 둔다

    def test_bad(self):
        for change in ({"stance": 5}, {"next": 2}, {"views": []}, {"views": [dict(GOOD["us"]["views"][0], k="없는코드")]}):
            with self.assertRaises(ValueError):
                B.parse(json.dumps(dict(GOOD, us=dict(GOOD["us"], **change))), SRC)
        with self.assertRaises(ValueError):
            B.parse("읽을 수 없습니다", SRC)

    def test_timed_text(self):
        vtt = "WEBVTT\nKind: captions\n\n00:00:01.000 --> 00:00:03.000\n안녕<c>하세요</c>\n\n00:00:03.000 --> 00:00:05.000\n안녕하세요\n반갑습니다\n\n00:01:05.000 --> 00:01:07.000\n끝\n"
        self.assertEqual(B.timed_text(vtt).split(), ["[0:01]", "안녕하세요", "반갑습니다", "[1:05]", "끝"])


class Day(unittest.TestCase):
    def test_title_first(self):
        self.assertEqual(B.day_of("[모닝브리핑] 261228 제목", at(26, 10)), "20261228")  # 토요일에 올린 월요일 것
        self.assertEqual(B.day_of("[모닝브리핑] 269999 제목", at(29)), "20261229")
        self.assertEqual(B.day_of("[모닝브리핑] 251229 작년 날짜로 잘못 적음", at(29)), "20261229")


class Run(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d, self.asks, self.told, self.feeds = self.dir.name, [], [], 0
        self.answer, self.subs, self.calc = json.dumps(GOOD, ensure_ascii=False), (SRC, "ko"), CALC
        self.entries = [("aaaaaaaaaaa", "[모닝브리핑] 261228 옛것", "2026-12-26T01:00:00+00:00"), ("bbbbbbbbbbb", "[모닝브리핑] 261229 새것", "2026-12-28T20:50:00+00:00"), ("ccccccccccc", "261229 다른 영상", "2026-12-28T20:55:00+00:00")]

        def feed(_):
            self.feeds += 1
            return FEED % "".join(ENTRY % e for e in self.entries)

        def ask(src):
            self.asks.append(src)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer, .08

        def sub(_y, _v, convert):
            B.fetch_youtube.last_status[0] = "ok" if self.subs[0] else "none"
            return self.subs

        for target, name, new in ((B, "conf", lambda: {"channel_id": "UC", "title": "[모닝브리핑]", "dir": d}), (B, "STATE", d + "/state.json"), (B, "ask", ask), (B, "mac_notify", lambda text, go: self.told.append(text)),
                                  (B.viewsig, "LOG", d + "/log.json"), (B.viewsig, "BRIEF", d + "/brief.json"), (B.viewsig, "RULES", "20261228"), (B.viewsig, "asof", lambda _d: self.calc),
                                  (B.fetch_youtube, "read_feed", feed), (B.fetch_youtube, "fetch_transcript", sub), (B.fetch_youtube, "find_ytdlp", lambda: "x")):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def go(self, now=None, online=True):
        return B.run_if_due(lambda: online, now=now or at(29), fill=lambda: None)

    def log(self):
        return B.load_json(B.viewsig.LOG, [])

    def test_once_a_day(self):
        self.assertEqual(len(self.go()), 2)
        (x,) = self.log()
        self.assertEqual((x["date"], x["id"], x["kr"], x["calc"]), ("20261229", "bbbbbbbbbbb", {"stance": 1, "next": None}, CALC))
        self.assertEqual(B.load_json(B.viewsig.BRIEF, {})["date"], "20261229")
        self.assertEqual((self.go(at(29, 9)), len(self.asks), self.feeds), ([], 1, 1))  # 찾은 날에는 다시 묻지도, 확인하지도 않는다

    def test_hours_and_offline(self):
        self.assertEqual((self.go(at(29, 3)), self.go(online=False), self.feeds), ([], [], 0))

    def test_calc_comes_later(self):  # 06시에 읽으면 미국 장이 덜 끝나 비교는 다음 번에 붙는다
        self.calc = None
        self.go(at(29, 6))
        self.assertNotIn("calc", self.log()[0])
        self.calc = CALC
        self.assertEqual(len(self.go(at(29, 7, 40))), 1)
        self.assertEqual(self.log()[0]["calc"], CALC)
        self.calc = dict(CALC, kr=dict(CALC["kr"], score=-99))
        self.go(at(29, 8))
        self.assertEqual(self.log()[0]["calc"], CALC)  # 한 번 적은 값은 그대로

    def test_ask_limit(self):  # Claude가 계속 실패하면 세 번에서 멈추고 한 번 알린다
        self.answer = RuntimeError("한도")
        for h in range(6, 12):
            self.go(at(29, h))
        self.assertEqual((len(self.asks), len(self.told), self.log()), (3, 1, []))

    def test_no_subtitles_yet(self):
        self.subs = ("", "")
        self.assertIn("자막이 아직", self.go()[0])
        self.subs = ("english only", "en")
        self.go()
        self.assertEqual((self.asks, self.log()), ([], []))
        self.subs = (SRC, "ko")
        self.go()
        self.assertEqual(len(self.log()), 1)

    def test_feed_error_still_settles(self):
        self.calc = None
        self.go(at(29, 6))
        self.calc = CALC
        with mock.patch.object(B.fetch_youtube, "read_feed", side_effect=RuntimeError("HTTP 404")):
            out = self.go(at(30, 7))
        self.assertIn("확인 실패", out[0])
        self.assertEqual(self.log()[0]["calc"], CALC)


class Conf(unittest.TestCase):
    def test_off(self):
        full = {"channel_id": "UC", "title": "t", "dir": "d"}
        for s, want in (({"briefing_read": True, "briefing": full}, full), ({"briefing_read": False, "briefing": full}, None), ({"briefing_read": True}, None), ({"briefing_read": True, "briefing": {"title": "t"}}, None)):
            with mock.patch.object(B.common, "settings", lambda: s):
                self.assertEqual(B.conf(), want)


if __name__ == "__main__":
    unittest.main()
