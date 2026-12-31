"""윈도우판 시험: python windows/test_windows.py  (맥에서도 대부분 돌아간다. 인터넷·실제 자료는 쓰지 않는다)

예약 등록, 알림, 바로가기, Edge 창을 실제로 해 보는 시험은 깃허브의 윈도우 컴퓨터에서만 돈다(열려 있는 Edge를 닫고 바로가기를 지우기 때문).
"""
import glob
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import app  # noqa: E402
import server  # noqa: E402
import setup  # noqa: E402
import tasks  # noqa: E402
import words  # noqa: E402
from server import WIN, osdep  # noqa: E402

REAL = WIN and os.environ.get("GITHUB_ACTIONS") == "true"
ECHO = "import json,sys\nx=sys.stdin.buffer.read().decode()\nprint(json.dumps({'ok':True,'args':sys.argv[1:],'got':json.loads(x) if x else None,'script':__file__[-9:]}, ensure_ascii=False))\n"


def read(*rel):
    with open(os.path.join(ROOT, *rel), encoding="utf-8") as f:
        return f.read()


def wait(f, sec=20):
    until = time.time() + sec
    while time.time() < until:
        if f():
            return True
        time.sleep(.05)
    return False


class Fake(unittest.TestCase):
    """진짜 화면 파일과 가짜 스크립트로 된 임시 갤러리"""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = os.path.join(os.path.realpath(d.name), "한글 폴더")
        for rel in ("scripts", "data/newsstand", "infographics", "windows", "invest"):
            os.makedirs(os.path.join(self.root, *rel.split("/")))
        for n in ("db.py", "market.py", "admin.py"):
            self.put("scripts/" + n, ECHO)
        self.put("scripts/update.py", "import sys,time\nprint('[12:00] 새 영상 확인 중…',flush=True)\ntime.sleep(.3)\nprint('완료 😀 '+sys.argv[-1],flush=True)\n")
        self.put("index.html", "<!DOCTYPE html><html><head><title>t</title></head><body>⌘Enter 저장 · 맥 알림</body></html>")
        self.put("invest/a.js", "// 맥이 켜져 있을 때\nvar launchd = '이 맥에만';")
        self.put("data/gallery-data.js", "window.D='맥 알림';")
        self.put("data/secret.json", "{}")
        self.put("infographics/2026-12-29.html", "<p>그림</p>")
        self.put("kis.env", "KEY=1")
        self.put("notes/ideas.md", "메모")
        self.put("notes/images/20261230-114616-5c794447.png", "그림")
        self.put("data/telegram.json", "{}")
        shutil.copy(os.path.join(HERE, "bridge.js"), os.path.join(self.root, "windows"))
        self.g = server.Gallery(self.root)
        self.s = server.Server(self.g, 0)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def put(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def req(self, path, body=None, cookie=True, **head):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_address[1], timeout=30)
        self.addCleanup(c.close)
        h = {"Cookie": "a=1; dg=" + self.s.token} if cookie else {}
        if body is not None:
            h.update({"Origin": "http://" + self.s.host, "X-Gallery": "1"})
        h.update({k.replace("_", "-"): v for k, v in head.items()})
        c.request("GET" if body is None else "POST", path, body if body is None or isinstance(body, bytes) else json.dumps(body).encode(), {k: v for k, v in h.items() if v is not None})
        r = c.getresponse()
        return r.status, r.read() if "event-stream" not in (r.getheader("Content-Type") or "") else r, r

    def msg(self, m):
        st, b, _ = self.req("/app/msg", m)
        return json.loads(b) if st == 200 else st


class Guard(Fake):
    def test_key(self):
        self.assertEqual(self.req("/index.html", cookie=False)[0], 403)
        self.assertEqual(self.req("/data/gallery-data.js", cookie=False)[0], 403)  # 다른 웹사이트가 <script>로 불러 가지 못한다
        self.assertEqual(self.req("/index.html", Cookie="dg=" + "x" * 43)[0], 403)
        self.assertEqual(self.req("/open?k=no", cookie=False)[0], 403)
        st, _, r = self.req("/open?k=" + self.s.token, cookie=False)
        self.assertEqual((st, r.getheader("Location")), (302, "/index.html"))
        self.assertIn("HttpOnly; SameSite=Strict", r.getheader("Set-Cookie"))

    def test_host_and_origin(self):
        self.assertEqual(self.req("/index.html", Host="evil.example")[0], 403)
        self.assertEqual(self.req("/open?k=" + self.s.token, cookie=False, Host="evil.example")[0], 403)
        ok = {"action": "watch", "id": "abcdefghijk", "on": True}
        for head in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": None}, {"X_Gallery": None}, {"Cookie": None}):
            self.assertEqual(self.req("/app/msg", ok, **head)[0], 403, head)
        self.assertEqual(self.req("/app/msg", ok)[0], 200)

    def test_only_pages(self):
        for p in ("/index.html", "/", "/invest/a.js?v=3", "/data/gallery-data.js?t=1", "/infographics/2026-12-29.html", "/windows/bridge.js"):
            self.assertEqual(self.req(p)[0], 200, p)
        self.assertEqual(self.req("/notes/images/20261230-114616-5c794447.png")[0], 200)
        for p in ("/kis.env", "/notes/ideas.md", "/notes/images/", "/notes/images/../ideas.md", "/data/telegram.json", "/data/secret.json", "/scripts/db.py", "/windows/server.py", "/invest/", "/data/", "/invest/../kis.env", "/invest/..%2fkis.env", "/data/..%5c..%5ckis.env",
                  "/index.html::$DATA", "/index.html%00.js", "/C:/Windows/win.ini", "//index.html/..", "/data/nope.js", "/.git/config"):
            self.assertEqual(self.req(p)[0], 404, p)

    def test_no_way_out_by_link(self):
        try:
            os.symlink(os.path.join(self.root, "kis.env"), os.path.join(self.root, "data", "link.js"))
        except OSError:
            self.skipTest("바로가기를 만들 권한이 없음")
        self.assertEqual(self.req("/data/link.js")[0], 404)

    def test_big_body(self):
        self.assertEqual(self.req("/app/msg", b"", Content_Length=str(server.MAX_BODY + 1))[0], 413)


class Page(Fake):
    def test_words_and_bridge(self):
        _, b, _ = self.req("/index.html")
        t = b.decode()
        self.assertLess(t.index("windows/bridge.js"), t.index("<title>"))  # 화면 코드보다 먼저 돌아야 앱으로 알아본다
        self.assertIn("Ctrl+Enter 저장 · 윈도우 알림", t)
        self.assertEqual(self.req("/invest/a.js")[1].decode(), "// 컴퓨터가 켜져 있을 때\nvar launchd = '이 컴퓨터에만';")
        self.assertEqual(self.req("/data/gallery-data.js")[1].decode(), "window.D='맥 알림';")  # 모은 자료는 바꾸지 않는다

    def test_infographic_is_boxed(self):
        _, b, r = self.req("/infographics/2026-12-29.html")
        self.assertTrue(r.getheader("Content-Security-Policy").startswith("sandbox "))
        self.assertNotIn("allow-same-origin", r.getheader("Content-Security-Policy"))
        self.assertIn(b"galleryLink", b)

    def test_every_page_file(self):
        """진짜 화면 파일을 모두 내보낼 수 있고, 맥 전용 말이 남지 않고, 바꾼 뒤에도 문법이 맞다"""
        html = read("index.html")
        refs = re.findall(r'(?:src|href)="((?:%s|data|windows)/[^"?]+)' % "|".join(server.UI), html)
        self.assertGreater(len(refs), 30)
        for r in refs + ["docs/manual.html"]:
            self.assertTrue(any(p.fullmatch(r) for p in server.PAGES), r)
        node = shutil.which("node")
        files = ["index.html", "docs/manual.html"] + [r for r in refs if not r.startswith("data/")]
        for r in files:
            t = words.fix(read(*r.split("/")))
            code = re.sub(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", "", t, flags=re.S)
            self.assertEqual(re.findall(r"(?<![가-힣])맥(?![가-힣]*락)[^\n]{0,20}|⌘|⌥|키체인|brew install", code), [], r)
            if node and r.endswith(".js"):
                p = subprocess.run([node, "--check", "-"], input=t.encode(), capture_output=True)
                self.assertEqual(p.returncode, 0, (r, p.stderr.decode("utf-8", "ignore")[:300]))

    def test_words(self):
        for a, b in (("맥이 켜져 있으면", "컴퓨터가 켜져 있으면"), ("맥을 켠 뒤", "컴퓨터를 켠 뒤"), ("이 맥의 자료", "이 컴퓨터의 자료"), ("맥 앱에서만", "앱에서만"), ("⌘Z", "Ctrl+Z"), ("⌘</kbd>", "Ctrl</kbd>"),
                     ("문맥이 맥락에 맞게 인맥은 산맥 너머", "문맥이 맥락에 맞게 인맥은 산맥 너머"), ("맥도날드 맥북", "맥도날드 맥북")):
            self.assertEqual(words.fix(a), b)
        with mock.patch.object(osdep, "WIN", True), mock.patch.object(osdep, "_words", None):
            self.assertEqual(osdep.words("맥 알림으로"), "윈도우 알림으로")
        self.assertEqual(osdep.words("맥 알림으로"), "윈도우 알림으로" if WIN else "맥 알림으로")
        common = read("scripts", "common.py")
        for line in re.findall(r'"(?:help|label|labels)": .*', common):
            self.assertEqual(re.findall(r"(?<![가-힣])맥[^\n]{0,12}|⌘|launchd|키체인", words.fix(line)), [], line[:60])


class Bridge(Fake):
    def test_scripts(self):
        r = self.msg({"action": "market", "req": 5, "payload": {"op": "가"}})
        self.assertEqual((r["cb"], r["args"][0], r["args"][1]["args"], r["args"][1]["got"], r["args"][1]["script"]), ("onMarketData", 5, ["--json"], {"op": "가"}, "market.py"))
        self.assertEqual(self.msg({"action": "admin", "req": 6, "payload": {}})["cb"], "onAdminData")
        r = self.msg({"action": "note", "req": 7, "payload": {"body": "😀"}})
        self.assertEqual((r["cb"], r["args"][1]["args"], r["args"][1]["got"]), ("onNoteSaved", ["note"], {"body": "😀"}))
        self.assertEqual(self.msg({"action": "leave", "req": 8, "payload": {}})["args"][1]["args"], ["leave"])
        self.assertEqual(self.msg({"action": "like", "id": "abcdefghijk", "on": False}), {"cb": "onLikeSaved", "args": ["abcdefghijk", True, False]})
        self.assertEqual(self.msg({"action": "watch", "id": "abcdefghijk", "on": True})["cb"], "onWatchSaved")

    def test_junk(self):
        for m in ({}, [], {"action": "x"}, {"action": "market", "payload": {}}, {"action": "market", "req": True, "payload": {}}, {"action": "admin", "req": 1, "payload": []}, {"action": "watch", "id": "a; rm"},
                  {"action": "update", "target": "../x"}, {"action": "app", "what": "open", "url": "file:///C:/x"}, {"action": "app", "what": "open", "url": "https://a.b/ --x"}, {"action": "app", "what": "nope"}):
            self.assertEqual(self.msg(m), 400, m)
        self.assertEqual(self.req("/app/msg", b"{")[0], 400)

    def test_script_fails(self):
        self.put("scripts/market.py", "raise SystemExit(1)")
        self.assertEqual(self.msg({"action": "market", "req": 1, "payload": {}})["args"], [1, {"ok": False, "error": "시세를 받지 못했어요"}])
        self.put("scripts/db.py", "raise SystemExit(1)")
        self.assertEqual(self.msg({"action": "like", "id": "abcdefghijk", "on": True})["args"], ["abcdefghijk", False, True])

    def test_open_link(self):
        with mock.patch("webbrowser.open") as f:
            self.assertEqual(self.msg({"action": "app", "what": "open", "url": "https://example.com/?a=1&b=%20"}), {"ok": True})
        f.assert_called_once_with("https://example.com/?a=1&b=%20")

    def test_update_tells_the_page(self):
        _, r, _ = self.req("/app/events")
        seen = []

        def read():
            ev = ""
            for raw in r:
                line = raw.decode().strip()
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    seen.append((ev, json.loads(line[6:])))
        threading.Thread(target=read, daemon=True).start()
        self.assertTrue(wait(lambda: [e for e, _ in seen] == ["state", "info"]), seen)
        self.assertEqual(self.msg({"action": "update", "target": "rebuild"}), {"ok": True})
        self.msg({"action": "update", "target": "youtube"})  # 도는 중에는 무시
        self.assertTrue(wait(lambda: any(e == "reload" for e, _ in seen)), seen)
        st = [v for e, v in seen if e == "state"]
        self.assertEqual([s["text"] for s in st][1:4], ["저장된 파일 다시 읽는 중…", "새 영상 확인 중…", "완료 😀 rebuild"])
        self.assertEqual((st[-1]["busy"], st[-1]["target"], st[1]["automatic"]), (False, "", False))
        with open(os.path.join(self.root, "data", "app-update.log"), encoding="utf-8") as f:
            self.assertEqual(f.read().count("완료 😀"), 1)

    def test_background_run(self):
        self.put("data/running.json", json.dumps({"pid": os.getpid(), "target": "youtube"}))
        self.g.look()
        self.assertEqual((self.g.state["busy"], self.g.state["automatic"]), (True, True))
        os.unlink(os.path.join(self.root, "data", "running.json"))
        self.g.look()
        self.assertEqual((self.g.state["busy"], self.g.state["text"]), (False, "자동 업데이트 끝"))

    def test_new_data_reloads(self):
        with mock.patch.object(self.g, "tell") as tell:
            self.g.look()
            tell.assert_not_called()
            os.utime(os.path.join(self.root, "data", "gallery-data.js"), (1, 1))
            self.g.look()
            self.assertIn(mock.call("reload", {}), tell.mock_calls)

    def test_idle(self):
        self.assertFalse(self.g.idle(1000))
        self.assertFalse(self.g.idle(1000 + server.IDLE))
        self.assertTrue(self.g.idle(1001 + server.IDLE))
        self.g.pages.add(1)
        self.assertFalse(self.g.idle(5000))
        self.g.pages.clear()
        self.g.mine = True
        self.assertFalse(self.g.idle(9000))  # 업데이트가 도는 동안에는 끝내지 않는다

    def test_schedule(self):
        got = []
        self.g.schedule = lambda on, s: got.append((on, tasks.times(s))) or on
        self.msg({"action": "schedule"})
        self.put("settings.json", '{"auto_update": false, "update_times": ["07:10", "bad", "24:00"]}')
        self.msg({"action": "schedule"})
        self.assertEqual(got, [(True, ["08:00", "16:30"]), (False, ["07:10"])])
        self.assertEqual((self.g.scheduled, self.g.state["text"]), (False, "자동 수집 꺼짐"))

        def fail(on, s):
            raise RuntimeError("거절")
        self.g.schedule = fail
        self.g.apply_schedule()
        self.assertIn("등록하지 못했어요: 거절", self.g.state["text"])


class Tasks(unittest.TestCase):
    def test_xml(self):
        x = tasks.xml(r"C:\Program Files\Py&3\pythonw.exe", r"C:\내 폴더\windows\app.py", r"C:\내 폴더", ["08:00", "16:30"], r"PC\사용자")
        t = ET.fromstring(x.split("?>", 1)[1])
        n = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
        self.assertEqual(t.find(".//%sCommand" % n).text, r"C:\Program Files\Py&3\pythonw.exe")
        self.assertEqual(t.find(".//%sArguments" % n).text, '"C:\\내 폴더\\windows\\app.py" --schedule')
        self.assertEqual(len(t.findall(".//%sCalendarTrigger" % n)), 2)
        self.assertEqual(t.find(".//%sInterval" % n).text, "PT30M")
        with mock.patch.object(osdep.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=x.encode("utf-16"))):
            self.assertEqual(osdep.task_info(), {"registered": True, "times": ["08:00", "16:30"]})


class Common(unittest.TestCase):
    """scripts/osdep.py: 맥과 윈도우에서 다르게 하는 일"""
    def test_lock(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.lock")
            a = osdep.lock(p)
            with self.assertRaises(osdep.Busy):
                osdep.lock(p)
            code = "import sys; sys.path.insert(0, sys.argv[1]); import osdep\ntry:\n osdep.lock(sys.argv[2]); print('free')\nexcept osdep.Busy:\n print('busy')"
            other = lambda: subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "scripts"), p], capture_output=True).stdout.decode().strip()  # noqa: E731
            self.assertEqual(other(), "busy")
            threading.Timer(.3, osdep.unlock, [a]).start()
            osdep.unlock(osdep.lock(p, 5))
            self.assertEqual(other(), "free")

    def test_alive(self):
        self.assertTrue(osdep.alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", ""])
        p.wait()
        self.assertFalse(osdep.alive(p.pid))
        self.assertFalse(osdep.alive(0))

    def test_new_york(self):
        ny = osdep._NewYork()
        for utc, local, off in (((2026, 3, 8, 6, 59), "01:59", -5), ((2026, 3, 8, 7, 0), "03:00", -4), ((2026, 11, 1, 5, 59), "01:59", -4), ((2026, 11, 1, 6, 0), "01:00", -5), ((2026, 12, 29, 14, 30), "09:30", -5)):
            t = datetime(*utc, tzinfo=timezone.utc)
            x = t.astimezone(ny)
            self.assertEqual((x.strftime("%H:%M"), x.utcoffset(), x.timestamp()), (local, timedelta(hours=off), t.timestamp()))

    def test_aes(self):  # NIST SP 800-38A의 CBC 예제
        import perf
        iv, plain = bytes(range(16)), bytes.fromhex("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51")
        for key, enc in (("2b7e151628aed2a6abf7158809cf4f3c", "7649abac8119b246cee98e9b12e9197d5086cb9b507219ee95db113a917678b2"),
                         ("8e73b0f7da0e6452c810f32b809079e562f8ead2522c6b7b", "4f021db243bc633d7178183a9fa071e8b4d9ada9ad7dedf4e5e738763f69145a"),
                         ("603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4", "f58c4c04d6e5f1ba779eabfb5f7bfbd69cfc4e967edb808d679f777bc6702c7d")):
            self.assertEqual(perf._aes_plain(bytes.fromhex(key), iv, bytes.fromhex(enc)), plain)

    def test_no_mac_only_calls(self):
        """공용 스크립트가 맥에만 있는 것을 osdep을 거치지 않고 부르면 윈도우에서 멈춘다"""
        for p in glob.glob(os.path.join(ROOT, "scripts", "*.py")):
            n = os.path.basename(p)
            if n == "osdep.py" or n.startswith("test_"):
                continue
            t = read("scripts", n)
            self.assertEqual(re.findall(r"import fcntl|os\.kill\(|\"/usr/bin/|\"/dev/null|ZoneInfo\(|\"--compressed\"|launchctl|text=True(?!, encoding)", t), [], n)


@unittest.skipUnless(REAL, "깃허브의 윈도우 컴퓨터에서만")
class Real(unittest.TestCase):
    def test_task(self):
        name = "DailyGallery Test"
        self.addCleanup(tasks.remove, name)
        tasks.register(name, app.pythonw(), app.APP, ROOT, ["07:10", "18:20"])
        with mock.patch.object(osdep, "TASK", name):
            self.assertEqual(osdep.task_info(), {"registered": True, "times": ["07:10", "18:20"]})
            tasks.register(name, app.pythonw(), app.APP, ROOT, ["09:00"])
            self.assertEqual(osdep.task_info()["times"], ["09:00"])
            tasks.remove(name)
            self.assertEqual(osdep.task_info(), {"registered": False, "times": []})

    def test_toast(self):
        r = osdep.powershell(osdep._TOAST, {"DG_APP": "데일리 갤러리", "DG_TITLE": "시험 & <b>", "DG_TEXT": "$(whoami) 'x' \"y\" 😀"})
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "ignore")[:500])

    def test_shortcuts(self):
        setup.shortcuts()
        r = osdep.powershell("[Environment]::GetFolderPath('Desktop')")
        p = os.path.join(r.stdout.decode("utf-8", "ignore").strip(), setup.NAME + ".lnk")
        self.assertTrue(os.path.exists(p), p)
        setup.shortcuts(remove=True)
        self.assertFalse(os.path.exists(p))

    def test_replace_while_reading(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a"), os.path.join(d, "b")
            for p in (a, b):
                open(p, "w").close()
            f = open(b)
            threading.Timer(.4, f.close).start()
            os.replace(a, b)
            self.assertFalse(os.path.exists(a))

    def test_awake_and_curl(self):
        osdep.keep_awake()
        r = subprocess.run([osdep.CURL, "-sSL", *osdep.GZ, "--max-time", "20", "-w", "\n%{http_code}", "https://api.github.com/zen"], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_window(self):
        """Edge 창을 실제로 띄워 화면이 앱에 이어지고, 창을 닫으면 앱도 끝나는지"""
        self.assertTrue(app.browser())
        g = server.Gallery()
        s = server.bind(g)
        self.addCleanup(s.server_close)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.shutdown)
        asked = []
        old = g.handle
        g.handle = lambda m: asked.append(m.get("action")) or old(m)
        app.window(s.url)
        self.assertTrue(wait(lambda: g.pages, 90), "창이 앱에 이어지지 않음")
        self.assertTrue(wait(lambda: "market" in asked, 60), asked)  # 투자 탭이 열리면 시세를 달라고 한다
        exe = os.path.basename(app.browser())
        subprocess.run(["taskkill", "/IM", exe, "/F"], capture_output=True)
        self.assertTrue(wait(lambda: not g.pages, 30))


if __name__ == "__main__":
    unittest.main()
