#!/usr/bin/env python3
"""쇼츠에 밀려난 긴 영상도 받는지 (scripts/fetch_youtube.py). 인터넷은 쓰지 않는다: python3 scripts/test_fetch_feed.py"""
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_youtube as yt  # noqa: E402

CID = "UC" + "a" * 22


def feed(items):
    """[(영상ID, 몇 시간 전, 쇼츠인지)] → 유튜브 피드"""
    rows = "".join('<entry><yt:videoId>%s</yt:videoId><title>%s</title><link rel="alternate" href="https://www.youtube.com/%s%s"/><published>%s</published></entry>'
                   % (i, i, "shorts/" if short else "watch?v=", i, (yt.now_kst() - timedelta(hours=ago)).isoformat()) for i, ago, short in items)
    return '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">%s</feed>' % rows


SHORTS = [("short%06d" % n, n + 1, True) for n in range(15)]  # 15시간 전까지 모두 쇼츠
LONG = [("long0000001", 5, False), ("long0000002", 40, False), ("long0000003", 100, False), ("long0000004", 300, False)]


class Feed(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        self.main, self.long, self.asked = feed(SHORTS), feed(LONG), []
        paths = {n: os.path.join(t.name, n) for n in ("SEEN_PATH", "BACKFILL_PATH", "CACHE_PATH", "STATUS_PATH", "CHANNEL_STATE_PATH", "CHANNELS_MD")}
        with open(paths["CHANNELS_MD"], "w", encoding="utf-8") as f:
            f.write("- 시험 | https://www.youtube.com/@test | %s\n" % CID)
        self.state(24 * 30)
        with open(paths["BACKFILL_PATH"], "w") as f:
            json.dump({CID: "2026-01-01T00:00:00+09:00"}, f)
        for m in [mock.patch.object(yt, k, v) for k, v in paths.items()] + [
                mock.patch.object(yt, "QUEUE_DIR", t.name), mock.patch.object(yt, "DATA_DIR", t.name), mock.patch.object(yt, "ensure_dirs"),
                mock.patch.object(yt, "summary_exists", return_value=False), mock.patch.object(yt, "find_ytdlp", return_value=None),
                mock.patch.object(yt, "read_feed", self.read), mock.patch("builtins.print")]:
            m.start()
            self.addCleanup(m.stop)

    def state(self, hours):
        """마지막으로 잘 받은 때"""
        with open(os.path.join(self.dir, "CHANNEL_STATE_PATH"), "w") as f:
            json.dump({"시험": {"last_ok_at": (yt.now_kst() - timedelta(hours=hours)).isoformat(timespec="seconds"), "last_error": "", "fails": 0}}, f)

    def read(self, cid, long_only=False):
        self.asked.append(long_only)
        got = self.long if long_only else self.main
        if isinstance(got, Exception):
            raise got
        return got

    def run_once(self):
        st = yt.main(["--no-build"])
        return st["channels"][0], sorted(q["id"] for q in st["queued"])

    def test_pushed_out_by_shorts(self):  # 오래 쉰 채널: 7일 안의 긴 영상만
        ch, got = self.run_once()
        self.assertTrue(ch["ok"])
        self.assertEqual(got, ["long0000001", "long0000002", "long0000003"])
        self.assertEqual(self.run_once()[1], [])  # 두 번 담지 않는다

    def test_asks_only_when_needed(self):  # 15개가 지난번까지 닿거나 쇼츠가 없으면 한 번만 읽는다
        self.state(2)
        self.main = feed(SHORTS[:14] + [("long0000009", 30, False)])
        self.run_once()
        self.main = feed([("video%06d" % n, n + 1, False) for n in range(15)])
        self.run_once()
        self.assertEqual(self.asked, [False, False])

    def test_no_long_videos(self):  # 쇼츠만 올리는 채널은 실패가 아니다
        self.long = RuntimeError("HTTP 404")
        ch, got = self.run_once()
        self.assertEqual((ch["ok"], got), (True, []))

    def test_long_list_fails(self):  # 읽은 것은 담고, 실패로 남겨 다음에 따라잡는다
        self.main, self.long = feed(SHORTS[:14] + [("long0000001", 5, False)]), RuntimeError("HTTP 503")
        ch, got = self.run_once()
        self.assertEqual((ch["ok"], got), (False, ["long0000001"]))
        self.assertIn("HTTP 503", ch["error"])
        self.long = feed(LONG)
        ch, got = self.run_once()
        self.assertEqual((ch["ok"], got), (True, ["long0000002", "long0000003"]))

    def test_address(self):
        with mock.patch.object(yt, "curl", side_effect=lambda u: u):
            read = type(self).REAL
            self.assertTrue(read(CID).endswith("?channel_id=" + CID))
            self.assertTrue(read(CID, long_only=True).endswith("?playlist_id=UULF" + CID[2:]))


Feed.REAL = staticmethod(yt.read_feed)

if __name__ == "__main__":
    unittest.main()
