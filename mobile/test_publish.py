#!/usr/bin/env python3
"""올리기 시험: python3 mobile/test_publish.py  (시세를 받거나 GitHub에 올리지는 않아요)"""
import ctypes
import gzip
import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import inbox  # noqa: E402
import publish  # noqa: E402

KEY = bytes(range(32))


def unseal(key, name, blob):
    body, tag = blob[:-32], blob[-32:]
    want = hmac.new(publish.derive(key, b"mac"), name.encode() + b"\0" + body, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError("확인값이 달라요")
    iv, ct = body[4:20], body[20:]
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    buf, n = ctypes.create_string_buffer(len(ct)), ctypes.c_size_t(0)
    k = publish.derive(key, b"enc")
    rc = lib.CCCrypt(1, 0, 1, k, ctypes.c_size_t(32), iv, ct, ctypes.c_size_t(len(ct)), buf, ctypes.c_size_t(len(buf)), ctypes.byref(n))
    if rc:
        raise ValueError(rc)
    return gzip.decompress(buf.raw[:n.value])


class PublishTest(unittest.TestCase):
    def test_seal(self):
        plain = "삼성전자 183,900".encode() * 50
        a, b = publish.seal(KEY, "market", plain), publish.seal(KEY, "market", plain)
        self.assertNotEqual(a, b)  # 같은 내용도 매번 다른 암호문
        self.assertEqual(unseal(KEY, "market", a), plain)
        for key, name, blob in ((b"x" * 32, "market", a), (KEY, "feed", a), (KEY, "market", a[:30] + b"\0" + a[31:])):
            with self.assertRaises(ValueError):
                unseal(key, name, blob)

    def test_hkdf(self):  # 브라우저의 HKDF와 같은 표준인지: RFC 5869 시험값 1
        self.assertEqual(hmac.new(bytes(range(13)), b"\x0b" * 22, hashlib.sha256).hexdigest()[:16], "077709362c2e32df")

    def test_build_real_data(self):
        items = publish.payloads()
        with tempfile.TemporaryDirectory() as site:
            state = publish.build(site, KEY, {}, items)
            publish.check_site(site)
            before = {f: os.stat(os.path.join(site, "d", f)).st_mtime_ns for f in os.listdir(os.path.join(site, "d"))}
            for name, value in items.items():
                with open(os.path.join(site, "d", name + ".bin"), "rb") as f:
                    self.assertEqual(json.loads(unseal(KEY, name, f.read())), json.loads(json.dumps(value)))
            publish.build(site, KEY, state, items)  # 그대로면 다시 쓰지 않는다
            self.assertEqual(before, {f: os.stat(os.path.join(site, "d", f)).st_mtime_ns for f in os.listdir(os.path.join(site, "d"))})
            items.pop(next(iter(items)))
            publish.build(site, KEY, state, items)
            self.assertEqual(len(os.listdir(os.path.join(site, "d"))), len(items))

    def test_stops_on_stray_file(self):
        for rel, text in (("keys.env", "A=1"), ("d/market.json", "{}"), ("d/market.bin", '{"plain":1}')):
            with tempfile.TemporaryDirectory() as site:
                publish.build(site, KEY, {}, {"notes": {"items": []}})
                with open(os.path.join(site, rel), "w") as f:
                    f.write(text)
                with self.assertRaises(RuntimeError, msg=rel):
                    publish.check_site(site)

    def test_push(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, bare = os.path.join(tmp, "site"), os.path.join(tmp, "bare.git")
            subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
            count = lambda: subprocess.run(["git", "-C", bare, "rev-list", "--count", "main"], stdout=subprocess.PIPE).stdout.strip()
            with mock.patch.object(publish, "SITE", site), mock.patch.object(publish.time, "sleep"), \
                    mock.patch.object(publish, "remote_url", return_value=bare) as url:
                state = publish.build(site, KEY, {}, {"notes": {"items": [1]}})
                self.assertTrue(publish.push())
                self.assertFalse(publish.push())  # 그대로면 올리지 않는다
                publish.build(site, KEY, state, {"notes": {"items": [2]}})
                url.return_value = os.path.join(tmp, "none.git")  # 인터넷이 안 될 때
                with self.assertRaises(RuntimeError):
                    publish.push()
                url.return_value = bare
                self.assertTrue(publish.push())  # 못 올린 것은 다음 차례에 올린다
                self.assertEqual(count(), b"1")  # 커밋은 늘 하나

    def test_inbox_accepts_only_known(self):
        aid = "1798200000000-0a1b2c3d"
        def blob(a, name="act-" + aid, key=KEY):
            return publish.seal(key, name, json.dumps(a).encode())
        note = {"id": aid, "op": "note", "text": "생각"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(inbox, "DONE", os.path.join(tmp, "d.json")), \
                mock.patch.object(inbox, "run", return_value=(0, '{"ok":true}', "")) as run, mock.patch.object(publish, "log"):
            done = []
            for bad in (b"", b"x" * 500, blob(note, key=b"k" * 32), blob(note, name="act-other"), blob(note)[:-1],
                        blob(dict(note, op="delete")), blob(dict(note, id="1")), blob([1])):
                self.assertFalse(inbox.apply(aid, bad, KEY, done))
            run.assert_not_called()
            self.assertTrue(inbox.apply(aid, blob(note), KEY, done))
            self.assertFalse(inbox.apply(aid, blob(note), KEY, done))  # 같은 동작은 한 번만
            run.assert_called_once()
            self.assertEqual(done, [[aid, ""]])

    def test_inbox_checks_values(self):
        with mock.patch.object(inbox, "run", return_value=(0, '{"ok":true}', "")) as run:
            self.assertTrue(inbox.OPS["seen"]({"video": "--help; rm", "on": True}))
            self.assertTrue(inbox.OPS["watch-add"]({"market": "zz", "symbol": "NVDA"}))
            self.assertTrue(inbox.OPS["watch-add"]({"market": "us", "symbol": "../x"}))
            run.assert_not_called()
            self.assertEqual(inbox.OPS["watch-add"]({"market": "us", "symbol": "NVDA", "extra": 1}), "")
            self.assertEqual(run.call_args[0][2], {"op": "watch-add", "market": "us", "symbol": "NVDA", "name": ""})
            run.return_value = (0, '{"ok":false,"error":"이미 관심종목에 있어요"}', "")
            self.assertEqual(inbox.OPS["watch-add"]({"market": "us", "symbol": "NVDA"}), "")

    def test_note_reminder(self):
        row = {"text": "다음 주 확인", "remind_on": "2027-01-04", "notified_on": "2027-01-04"}
        with mock.patch.object(publish, "load_js", return_value=[row]):
            item = publish.notes()["items"][0]
            self.assertEqual(item["remind_on"], row["remind_on"])
            self.assertNotIn("notified_on", item)
        with mock.patch.object(inbox, "run", return_value=(0, '{"ok":true}', "")) as run:
            self.assertEqual(inbox.do_note(row), "")
            self.assertEqual(run.call_args[0][2]["remind_on"], row["remind_on"])

    def test_todo(self):
        now = publish.date.today()
        week = (now - publish.timedelta(days=now.weekday())).isoformat()
        docs = {"goals": {"list": []}, "w" + week: {"note": "비밀"}, "t_a": {"text": "이번 주", "week": week, "phase": "week"},
                "t_b": {"text": "오늘", "due": now.isoformat(), "done": True}, "t_c": {"text": "옛날", "due": "2020-01-01"},
                "t_d": {"text": "지움", "due": now.isoformat(), "deleted": True}, "t_e": {"text": "날짜 없음", "phase": "now"}}
        with mock.patch.object(publish, "load_js", return_value=docs):
            self.assertEqual([t["id"] for t in publish.todo()["items"]], ["t_a", "t_b"])
        add = {"id": "1798200000000-0a1b2c3d", "todo": "t_x1", "text": " 책  읽기 ", "due": "2026-12-28", "week": ""}
        with mock.patch.object(inbox, "run", return_value=(0, '{"ok":true}', "")) as run:
            for bad in ({"todo": "goals"}, {"todo": "t_x;1"}, {"text": " "}, {"due": "2026-02-30"}, {"due": ""}, {"week": "2026-12-28"}, {"due": "", "week": "2026-12-29"}):
                self.assertTrue(inbox.OPS["todo-add"](dict(add, **bad)), bad)
            self.assertTrue(inbox.OPS["todo-done"]({"todo": "settings", "on": True}))
            run.assert_not_called()
            self.assertEqual(inbox.OPS["todo-add"](add), "")
            d = run.call_args[0][2]["data"]
            self.assertEqual((d["text"], d["due"], d["week"], d["phase"], d["order"]), ("책 읽기", "2026-12-28", None, "week", 1798200000000))
            self.assertEqual(inbox.OPS["todo-done"]({"todo": "t_x1", "on": True, "date": "2026-12-28", "text": "x"}), "")
            self.assertEqual(run.call_args[0][2], {"id": "t_x1", "patch": {"done": True, "doneAt": "2026-12-28"}})

    def test_check_now(self):  # 화면을 보고 있는 동안 5분을 기다리지 않고 확인 (scripts/admin.py)
        sys.path.insert(0, os.path.join(publish.ROOT, "scripts"))
        import admin
        with tempfile.TemporaryDirectory() as d:
            agent, token, tick = (os.path.join(d, n) for n in ("agent.plist", ".token", ".tick.json"))
            with mock.patch.object(admin, "PHONE", d), mock.patch.object(admin, "PHONE_AGENT", agent), mock.patch.object(admin.subprocess, "Popen") as run:
                ask = lambda: admin.handle({"op": "phone"})  # noqa: E731
                self.assertEqual(ask(), {"ok": True, "on": False})  # 폰을 연결하지 않은 맥
                open(token, "w").close()
                self.assertFalse(ask()["on"])  # 자동을 꺼 두었으면 부르지 않는다
                run.assert_not_called()
                open(agent, "w").close()
                self.assertTrue(ask()["started"])
                self.assertEqual(run.call_args[0][0][1:], [os.path.join(d, "publish.py"), "--tick"])
                open(tick, "w").close()
                self.assertFalse(ask()["started"])  # 방금 확인했으면 다시 하지 않는다
                os.utime(tick, (time.time() - 60,) * 2)
                self.assertTrue(ask()["started"])
                self.assertEqual(run.call_count, 2)

    def test_only_expected_names(self):
        for name in publish.payloads():
            self.assertRegex(name, r"^(market|feed|bodies|notes|todo|names|news|briefs|(news|brief)-\d{4}-\d{2}-\d{2})$")


if __name__ == "__main__":
    unittest.main()
