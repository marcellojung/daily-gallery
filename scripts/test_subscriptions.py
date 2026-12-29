import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import subscriptions as sub

CID = "UC" + "a" * 22


class Subscriptions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.files = {k: Path(tmp.name, k + ".md") for k in sub.FILES}
        for mock in [patch.object(sub, 'FILES', self.files), patch.object(sub.common, 'DATA_DIR', tmp.name),
                     patch.object(sub.yt, 'CACHE_PATH', str(Path(tmp.name, 'cache')))]:
            mock.start()
            self.addCleanup(mock.stop)

    def test_blog(self):
        path = self.files["blog"]
        original = "# 목록\n\n- 테스트 | https://blog.naver.com/foobar | 보관 2021-01-01\n"
        path.write_text(original, encoding="utf-8")
        row = sub.handle({})["items"][0]
        paused = sub.handle(dict(action="pause", item=row))["items"][0]
        self.assertTrue(paused["paused"])
        self.assertEqual(paused["archive"], "2021-01-01")
        with self.assertRaises(ValueError):
            sub.handle(dict(action="remove", item=row))
        sub.handle(dict(action="resume", item=paused))
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        with patch.object(sub.blogs, 'read_rss', return_value=('작가', [{'title':'최신 글'}])):
            blog = sub.preview("https://m.blog.naver.com/PostView.naver?blogId=foo2&logNo=123")
        self.assertEqual(blog["latest"], '최신 글')
        sub.handle(dict(action='add', **blog))
        self.assertEqual(len(sub.blogs.parse_blogs(path.read_text(encoding="utf-8"))), 2)
        with self.assertRaises(ValueError):
            sub.handle(dict(action='add', **blog))
        sub.handle(dict(action="remove", item=sub.handle({})["items"][1]))
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_youtube(self):
        path = self.files["youtube"]
        path.write_text("# 구독 목록", encoding="utf-8")
        xml = '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015"><title>이름</title><entry><yt:videoId>abcdefghijk</yt:videoId><title>영상</title></entry></feed>'
        with patch.object(sub.yt, 'resolve_channel_id', return_value=CID), patch.object(sub.yt, 'read_feed', return_value=xml):
            item = sub.preview('https://youtube.com/@채널/videos')
        self.assertEqual(item['latest'], '영상')
        row = sub.handle(dict(action='add', **item))["items"][0]
        self.assertEqual(sub.common.parse_channels(path.read_text(encoding="utf-8"))[0]["channel_id"], CID)
        with self.assertRaises(ValueError):
            sub.handle(dict(action="add", url=CID, name="다른 이름"))
        sub.handle(dict(action="pause", item=row))
        self.assertFalse(sub.common.parse_channels(path.read_text(encoding="utf-8")))

    def test_windows_notepad(self):  # 윈도우 메모장은 줄 끝이 CRLF이고 앞에 BOM이 붙기도 한다
        for bom in (b"", b"\xef\xbb\xbf"):
            path = self.files["blog"]
            original = bom + "# 목록\r\n- 테스트 | https://blog.naver.com/foobar\r\n".encode("utf-8")
            path.write_bytes(original)
            row = sub.handle({})["items"][0]
            paused = sub.handle(dict(action="pause", item=row))["items"][0]
            self.assertTrue(paused["paused"])
            self.assertNotIn(b"\r\r", path.read_bytes())
            sub.handle(dict(action="resume", item=paused))
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual([p.name for p in path.parent.iterdir() if p.name.startswith("tmp")], [])  # 임시 파일이 남지 않는다

    def test_invalid(self):
        for value in ['file:///tmp/a', 'https://blog.naver.com.bad/abc', 'https://youtube.com/watch?v=abc', '@a%0Ab']:
            with self.assertRaises(ValueError):
                sub.address(value)
        for name in ["a|b","a\nb","", "a\u2028b"]:
            with self.assertRaises(ValueError):
                sub.handle(dict(action="add", url=CID, name=name))


if __name__ == "__main__":
    unittest.main()
