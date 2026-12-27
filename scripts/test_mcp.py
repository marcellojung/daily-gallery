"""MCP 서버 시험 (임시 DB로): python3 scripts/test_mcp.py"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import flow  # noqa: E402
import marketdb  # noqa: E402
import mcp_server as s  # noqa: E402
from common import now_kst  # noqa: E402

TODAY = now_kst().strftime("%Y-%m-%d")


def video(vid, title, tags, ideas, day=TODAY, status="done"):
    return (vid, day, "채널", title, "https://example.com/" + vid, day, status, "한줄", "## 핵심\n- 본문에만 있는 낱말 " + vid, json.dumps(tags), json.dumps(ideas), "youtube")


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        for m, k, v in ((s, "DATA_DIR", d), (db, "DB_PATH", os.path.join(d, "gallery.db")), (marketdb, "DATA_DIR", d), (marketdb, "DB", os.path.join(d, "market.db"))):
            p = mock.patch.object(m, k, v)
            p.start()
            cls.addClassCleanup(p.stop)
        g = db.connect()
        g.executescript("CREATE TABLE perf_hold (value INTEGER); INSERT INTO perf_hold VALUES (12345);")
        g.executemany("INSERT INTO videos (id,date,channel,title,url,published,status,one_liner,summary_md,tags,ideas,kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
            video("a", "반도체 이야기", ["마이크론"], ["마이크론 실적 확인"]), video("b", "마이크론 급등", [], [], "2020-01-01"),
            video("c", "유니마이크론", ["유니마이크론"], []), video("w", "마이크론 대기", [], [], TODAY, "pending")])
        g.commit()
        g.close()
        m = flow._db()
        m.execute("INSERT INTO flow VALUES ('MU','20261224',1,10,20,0,-30,0)")
        m.commit()
        m.close()
        with open(os.path.join(d, "market-cache.json"), "w", encoding="utf-8") as f:
            json.dump({"updated_at": "t", "quotes": {"MU": {"p": 1.5, "chp": 2}}, "config": {"watch": {"us": [{"symbol": "MU", "name": "마이크론"}]}}}, f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def ask(self, tool, **a):
        r = s.call(tool, a)
        t = r["content"][0]["text"]
        return t if r["isError"] else json.loads(t)

    def test_search(self):
        ids = lambda **a: [x["id"] for x in self.ask("search_summaries", **a)["items"]]  # noqa: E731
        self.assertEqual(ids(query="마이크론"), ["a", "c", "b"])  # 제목·태그·아이디어에 많이 나온 것부터, 대기는 빠짐
        self.assertEqual(ids(query="마이크론 실적"), ["a"])
        self.assertEqual(ids(query="마이크론", days=7), ["a", "c"])
        self.assertIn("본문에만", self.ask("search_summaries", query="본문에만")["items"][0]["found_in_body"])

    def test_stock(self):
        r = self.ask("stock", name="micron")
        self.assertEqual((r["symbol"], r["quote"]["price"], [x["id"] for x in r["summaries"]]), ("MU", 1.5, ["a", "b"]))
        self.assertEqual(r["net_buying_krw"]["1d"], {"외국인": "+10억", "기관": "+20억", "개인": "-30억", "기타법인(자사주 등)": "0억"})
        self.assertEqual([s.won(x) for x in (115150, -28912.4, 20000, 0.2, None)], ["+11조 5,150억", "-2조 8,912억", "+2조", "0억", None])
        self.assertIn("찾지 못했어요", self.ask("stock", name="없는 이름"))

    def test_private_and_write_blocked(self):
        for q in ("select * from perf_hold", "select count(*) from main.perf_hold", "select (select max(value) from perf_hold)", "with x as (select * from \"PERF_HOLD\") select * from x",
                  "select * from leave_docs", "delete from notes", "attach 'x' as y", "pragma table_info(videos)", "select 1; delete from notes"):
            r = self.ask("sql", query=q)
            self.assertIsInstance(r, str, q)
            self.assertNotIn("12345", r)
        self.assertEqual(self.ask("sql", query="select count(*) from videos;")["rows"], [[4]])

    def test_database_is_read_only(self):
        c = s.connect()
        c.set_authorizer(lambda *a: sqlite3.SQLITE_OK)  # 막는 장치를 꺼도 파일이 읽기 전용
        with self.assertRaises(sqlite3.OperationalError):
            c.execute("DELETE FROM notes")
        c.close()

    def test_protocol(self):
        r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})["result"]
        self.assertEqual((r["protocolVersion"], r["capabilities"]), ("2025-06-18", {"tools": {}}))
        self.assertEqual(s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999"}})["result"]["protocolVersion"], s.VERSIONS[0])
        self.assertIsNone(s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(s.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["error"]["code"], -32601)
        self.assertEqual(s.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "rm"}})["error"]["code"], -32602)

    def test_stdio(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": "둘", "method": "tools/list"}]
        r = subprocess.run([sys.executable, s.__file__], input=("\n".join(map(json.dumps, lines)) + "\n이상한 줄\n").encode(), capture_output=True, timeout=20)
        out = [json.loads(x) for x in r.stdout.decode().splitlines()]
        self.assertEqual([x["id"] for x in out], [1, "둘", None])
        self.assertEqual({t["name"] for t in out[1]["result"]["tools"]}, set(s.TOOLS))
        self.assertEqual(r.stderr, b"")


if __name__ == "__main__":
    unittest.main()
