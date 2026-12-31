"""가격 알림: 값 여러 개, 예전 표 옮기기, 텔레그램 (가짜 텔레그램 서버를 띄워 실제로 주고받는다). python3 scripts/test_pricealert.py"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db
import market
import pricealert as pa
import telegram as tg

TOKEN = "123456789:" + "Ab_-" * 9
WATCH = {"kr": [{"symbol": "005930.KS", "name": "삼성전자"}], "us": [], "fx": [{"symbol": "JPYKRW=X", "name": "원/엔"}], "cr": []}


class Fake(BaseHTTPRequestHandler):
    """텔레그램 흉내. server.updates = 봇에 온 말, server.sent = 봇이 보낸 말, server.fail = 돌려줄 오류"""
    def do_POST(self):
        body, s = json.loads(self.rfile.read(int(self.headers["Content-Length"]))), self.server
        _, token, method = self.path.split("/")
        if token != "bot" + TOKEN:
            out = {"ok": False, "error_code": 401, "description": "Unauthorized"}
        elif s.fail:
            out = {"ok": False, "error_code": s.fail, "description": "no"}
        else:
            if method == "sendMessage":
                s.sent.append((body["chat_id"], body["text"]))
            out = {"ok": True, "result": {"getMe": {"username": "my_test_bot"}, "getUpdates": s.updates}.get(method, {})}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        j = os.path.join
        self.srv = HTTPServer(("127.0.0.1", 0), Fake)
        self.srv.updates, self.srv.sent, self.srv.fail = [], [], 0
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.mac, self.go, self.mac_ok = [], [], True
        self.cache = j(t.name, "cache.json")
        for o, k, v in ((db, "DB_PATH", j(t.name, "g.db")), (db, "ensure_dirs", lambda: None), (pa, "OUT_JS", j(t.name, "a.js")), (tg, "PATH", j(t.name, "telegram.json")),
                        (tg, "API", "http://127.0.0.1:%d" % self.srv.server_port), (market, "load_watch", lambda: WATCH), (market, "CACHE", self.cache),
                        (pa, "mac_notify", lambda text, title, go=None: self.mac.append((title, text)) or self.go.append(go) or self.mac_ok)):
            m = mock.patch.object(o, k, v)
            m.start()
            self.addCleanup(m.stop)

    def quote(self, px, **kw):
        return {"005930.KS": dict({"p": px, "cur": "KRW"}, **kw)}

    def ask(self, sub, ok=True, **kw):
        r = pa.handle(dict(kw, sub=sub))
        self.assertEqual(r["ok"], ok, r)
        self.assertNotIn(TOKEN, json.dumps(r))
        return r

    def save(self, ok=True, **values):
        return self.ask("save", ok, symbol="005930.KS", values=values)

    def rules(self, kind="target"):
        return [(r["v"], bool(r["hit"])) for r in pa.view()["rules"] if r["k"] == kind]

    def connect(self):
        self.ask("tg-token", token=TOKEN)
        code = pa.view()["tg"]["code"]
        self.srv.updates = [{"message": {"chat": {"id": 77, "type": "private", "first_name": "나"}, "text": "/start " + code}}]
        return self.ask("tg-link")


class Rules(Base):
    def test_many(self):
        self.save(target=["90,000", 80000, "80000", ""], stop=[60000])
        self.assertEqual((self.rules(), self.rules("stop")), ([(80000, False), (90000, False)], [(60000, False)]))
        self.assertEqual(pa.check(self.quote(81000), WATCH), ["목표가 도달 · 삼성전자 — 지금 81,000 (목표가 80,000 이상)"])
        self.assertEqual(self.rules(), [(80000, True), (90000, False)])  # 닿은 것만 멈춘다
        self.assertEqual(pa.check(self.quote(82000), WATCH), [])
        self.save(target=[80000, 90000, 100000])  # 하나를 더해도 울린 표시는 그대로
        self.assertEqual(self.rules(), [(80000, True), (90000, False), (100000, False)])
        self.assertEqual(self.rules("stop"), [(60000, False)])
        self.assertEqual(len(pa.check(self.quote(105000), WATCH)), 1)  # 둘을 한꺼번에 넘으면 알림은 하나
        self.assertIn("목표가 90,000 · 100,000 이상", self.mac[-1][1])
        self.assertEqual(self.go[-1], "005930.KS")  # 누르면 그 종목으로
        self.save(target=[100000])
        self.assertEqual(self.rules(), [(100000, True)])
        self.save(target=[])
        self.assertEqual(self.rules(), [])
        self.save(target="110,000")  # 고치기 전에 열어 둔 화면은 값 하나만 보낸다
        self.assertEqual(self.rules(), [(110000, False)])
        self.save(target=None)
        self.assertEqual(self.rules(), [])

    def test_rearm(self):
        self.save(target=[80000, 90000])
        pa.check(self.quote(95000), WATCH)
        self.ask("save", symbol="005930.KS", values={"target": [90000]}, rearm=True)
        self.assertEqual(self.rules(), [(80000, True), (90000, False)])

    def test_refuse(self):
        with open(self.cache, "w", encoding="utf-8") as f:
            json.dump({"quotes": self.quote(85000)}, f)
        self.save(target=[90000])
        self.assertIn("목표가(80,000) 이상이에요", self.save(ok=False, target=[80000, 95000])["error"])
        self.assertIn("손절가(86,000) 이하예요", self.save(ok=False, stop=[86000])["error"])
        self.assertIn("5개까지", self.save(ok=False, target=list(range(90000, 90006)))["error"])
        for bad in ("-1", "abc", "nan", "inf", 0):
            self.save(ok=False, target=[90000, bad])
        self.ask("save", ok=False, symbol="AAPL", values={"target": [1]})
        self.assertEqual(self.rules(), [(90000, False)])  # 하나라도 틀리면 아무것도 바뀌지 않는다

    def test_skip(self):
        self.save(target=[80000], buy=[70000])
        for q in (self.quote(90000, stale=True), self.quote(None), self.quote(0), {}, self.quote(75000)):
            self.assertEqual(pa.check(q, WATCH), [])
        self.mac_ok = False  # 맥 알림을 보내지 못했으면 다음에 다시
        self.assertEqual(pa.check(self.quote(90000), WATCH), [])
        self.assertEqual(self.rules(), [(80000, False)])

    def test_old_table(self):
        with closing(sqlite3.connect(db.DB_PATH)) as c, c:
            c.execute("CREATE TABLE alert_rule (sym TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, set_at TEXT NOT NULL, hit_at TEXT, hit_px REAL, PRIMARY KEY (sym, kind))")
            c.executemany("INSERT INTO alert_rule VALUES (?,?,?,?,?,?)", [("005930.KS", "target", 80000, "2026-12-01", None, None), ("005930.KS", "buy", 60000, "2026-12-01", "2026-12-02T09:00:00+09:00", 59000)])
        self.assertEqual((self.rules(), self.rules("buy")), ([(80000, False)], [(60000, True)]))
        self.save(target=[80000, 90000])
        self.assertEqual(self.rules(), [(80000, False), (90000, False)])
        with closing(sqlite3.connect(db.DB_PATH)) as c:
            self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'alert_rule%' AND type='table'")], ["alert_rule"])


class Telegram(Base):
    def test_connect_and_send(self):
        self.assertEqual(pa.view()["tg"], {"step": "off"})
        for bad in ("", "hello", TOKEN + '"\nurl = "http://x'):
            self.assertIn("토큰 모양", self.ask("tg-token", ok=False, token=bad)["error"])
        self.assertIn("맞지 않아요", self.ask("tg-token", ok=False, token=TOKEN[:-1] + "x")["error"])
        self.assertEqual(pa.view()["tg"], {"step": "off"})
        v = self.ask("tg-token", token=" %s\n" % TOKEN)["alerts"]["tg"]
        self.assertEqual((v["step"], v["bot"]), ("link", "my_test_bot"))
        chat = {"id": 5, "type": "private", "first_name": "남"}
        self.srv.updates = [{"message": {"chat": chat, "text": t}} for t in ("/start", "안녕", "/start 000000")] + [{"message": {"chat": dict(chat, type="group"), "text": v["code"]}}, {"my_chat_member": {}}]
        self.assertIn("시작", self.ask("tg-link", ok=False)["error"])  # 번호를 모르는 사람, 단체방은 연결되지 않는다
        self.assertEqual(self.connect()["alerts"]["tg"], {"step": "on", "bot": "my_test_bot", "who": "나", "error": ""})
        self.save(target=[80000])
        self.mac_ok = False  # 맥 알림이 안 돼도 텔레그램으로는 간다
        pa.check(self.quote(81000), WATCH)
        self.assertEqual(self.srv.sent[-1], (77, "목표가 도달 · 삼성전자\n지금 81,000 (목표가 80,000 이상)"))
        self.assertEqual(self.rules(), [(80000, True)])
        n = len(self.srv.sent)
        pa.check(self.quote(82000), WATCH)
        self.assertEqual(len(self.srv.sent), n)
        self.mac_ok = True
        self.ask("test")
        self.assertIn("시험", self.srv.sent[-1][1])
        if os.name != "nt":
            self.assertEqual(os.stat(tg.PATH).st_mode & 0o777, 0o600)
        with open(pa.OUT_JS, encoding="utf-8") as f:
            self.assertNotIn(TOKEN, f.read())
        self.ask("tg-off")
        self.assertFalse(os.path.exists(tg.PATH))

    def test_retry(self):
        self.connect()
        self.save(target=[80000, 90000])
        n, self.srv.fail = len(self.srv.sent), 403
        pa.check(self.quote(81000), WATCH)
        self.assertIn("차단", pa.view()["tg"]["error"])
        self.assertTrue(pa.waiting())
        self.assertEqual(len(self.mac), 1)
        self.srv.fail = 0
        pa.check({}, WATCH)  # 막혔던 것은 다음 확인 때. 맥 알림은 또 울리지 않는다
        self.assertEqual((len(self.srv.sent) - n, len(self.mac), pa.waiting(), pa.view()["tg"]["error"]), (1, 1, False, ""))
        self.srv.fail = 429
        pa.check(self.quote(91000), WATCH)
        with closing(sqlite3.connect(db.DB_PATH)) as c, c:
            c.execute("UPDATE alert_out SET at='2020-01-01T00:00:00+09:00'")
        self.srv.fail = 0
        pa.check({}, WATCH)  # 하루 넘게 못 보낸 것은 버린다
        self.assertEqual((len(self.srv.sent) - n, pa.waiting()), (1, False))

    def test_offline(self):
        with mock.patch.object(tg, "API", "http://127.0.0.1:1"):
            r = self.ask("tg-token", ok=False, token=TOKEN)
        self.assertIn("인터넷", r["error"])


if __name__ == "__main__":
    unittest.main()
