"""아이디어에 붙인 이미지: 저장, 빼기, 삭제, 잘못된 것 거르기. python3 scripts/test_noteimages.py"""
import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db

PNG = b"\x89PNG\r\n\x1a\n" + b"chart" * 9
JPG = b"\xff\xd8\xff" + b"photo" * 9


def url(raw, kind="png"):
    return "data:image/%s;base64,%s" % (kind, base64.b64encode(raw).decode())


class Images(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, j = t.name, os.path.join
        for k, v in {"DB_PATH": j(t.name, "g.db"), "NOTES_JS": j(t.name, "notes.js"), "NOTES_MD": j(t.name, "notes", "ideas.md"), "IMG_DIR": j(t.name, "notes", "images"), "DATA_DIR": t.name}.items():
            m = mock.patch.object(db, k, v)
            m.start()
            self.addCleanup(m.stop)

    def note(self, ok=True, **req):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(req))), contextlib.redirect_stdout(out):
            code = db.main(["note"])
        res = json.loads(out.getvalue())
        self.assertEqual((code == 0, res["ok"]), (ok, ok), res)
        self.assertNotIn("_gone", res)
        return res.get("note") or res

    def files(self):
        return sorted(os.listdir(db.IMG_DIR)) if os.path.isdir(db.IMG_DIR) else []

    def test_life(self):
        n = self.note(op="add", text="돌파 확인", source_type="stock", source_id="005930.KS", source_title="삼성전자 · 1달 캔들", images=[url(PNG), url(JPG, "jpeg")])
        self.assertEqual((n["source_type"], n["source_id"], sorted(n["images"])), ("stock", "005930.KS", self.files()))
        with open(os.path.join(db.IMG_DIR, n["images"][0]), "rb") as f:
            self.assertEqual(f.read(), PNG)
        with open(db.NOTES_MD, encoding="utf-8") as f:
            md = f.read()
        self.assertIn("![](images/%s)" % n["images"][1], md)
        self.assertIn("종목 · 삼성전자 · 1달 캔들 (005930.KS)", md)
        with open(db.NOTES_JS, encoding="utf-8") as f:
            self.assertEqual(json.loads(f.read()[len("window.NOTES = "):-2])[0]["images"], n["images"])
        same = self.note(op="update", id=n["id"], status="done")  # 이미지를 말하지 않으면 그대로
        self.assertEqual(same["images"], n["images"])
        new = self.note(op="update", id=n["id"], text="", images=[n["images"][1], url(PNG)])  # 앞의 것을 빼고 하나 더. 글은 비워도 된다
        self.assertEqual((new["text"], new["images"][0], len(new["images"])), ("", n["images"][1], 2))
        self.assertEqual(sorted(new["images"]), self.files())
        self.note(ok=False, op="update", id=n["id"], text="", images=[])  # 글도 이미지도 없으면 안 되고, 아무것도 바뀌지 않는다
        self.assertEqual(sorted(new["images"]), self.files())
        self.note(op="delete", id=n["id"])
        self.assertEqual(self.files(), [])

    def test_only_image(self):
        self.assertEqual(self.note(op="add", text=" ", images=[url(PNG)])["text"], "")
        with open(db.NOTES_MD, encoding="utf-8") as f:
            self.assertIn("- [ ] (이미지)", f.read())
        self.note(ok=False, op="add", text=" ", images=[])

    def test_bad(self):
        good = url(PNG)
        for bad in (["../../settings.json"], ["20260101-000000-deadbeef.png"], [good, "data:text/html;base64,PGI+"], [good, "data:image/svg+xml;base64,PHN2Zz4="], [good, url(b"<html>")],
                    [url(PNG, "jpeg")], [good, "data:image/png;base64,@@@@"], [good, 3], [good, None], [good] * 7, "abc", {"a": 1}):
            self.note(ok=False, op="add", text="메모", images=bad)
            self.assertEqual(self.files(), [], bad)
        with mock.patch.object(db, "IMG_BYTES", 20):
            self.assertIn("너무 커요", self.note(ok=False, op="add", text="메모", images=[good])["error"])
        a, b = self.note(op="add", text="가", images=[good]), self.note(op="add", text="나", images=[good])
        self.note(ok=False, op="update", id=a["id"], images=b["images"])  # 다른 아이디어의 파일을 끌어다 쓰지 못한다
        self.assertEqual(len(self.files()), 2)

    def test_backup_elsewhere(self):
        n, to = self.note(op="add", text="가", images=[url(PNG)]), os.path.join(self.dir, "disk")
        with mock.patch.object(db, "settings", lambda: {"backup_dir": to}):
            db.backup()
        self.assertEqual(os.listdir(os.path.join(to, "images")), n["images"])


if __name__ == "__main__":
    unittest.main()
