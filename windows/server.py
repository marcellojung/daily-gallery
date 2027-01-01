"""화면(index.html)과 스크립트(scripts/)를 이어 주는 작은 중계 프로그램. 맥 앱의 GalleryWebView·GalleryModel과 같은 일을 한다.

- 이 컴퓨터(127.0.0.1)에서만 열리고, 켤 때마다 새로 만드는 열쇠가 있어야 답한다. 열쇠는 창을 열 때 쿠키로 심는다.
  다른 웹사이트가 몰래 이 주소를 부르지 못하게 주소(Host)·출처(Origin)도 확인한다.
- 내보내는 파일은 PAGES에 적은 것뿐이다. 앱키·토큰·DB·설정 파일은 주소를 알아도 받을 수 없다.
- 창이 모두 닫히면 스스로 끝난다.
"""
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "scripts")]
import osdep  # noqa: E402
import words  # noqa: E402

WIN = osdep.WIN
HIDE = {"creationflags": 0x08000000} if WIN else {}  # CREATE_NO_WINDOW: 까만 창이 뜨지 않게. 그 안에서 부르는 curl 등에도 이어진다
PORTS = range(47615, 47620)     # 화면이 기억하는 것(localStorage)이 주소에 딸려 있어서 되도록 늘 같은 번호를 쓴다
MAX_BODY = 64 * 1024 * 1024     # 내 성과의 엑셀 올리기까지
IDLE, FIRST = 20, 120           # 창이 하나도 없으면 이만큼 뒤에 끝냄 / 처음 창이 뜰 때까지 기다리는 시간(초)
UI = ("admin", "invest", "leave", "newsstand")
PAGES = [re.compile(p) for p in (
    r"index\.html", r"(?:%s)/[\w.-]+\.(?:js|css)" % "|".join(UI), r"newsstand/fonts/[\w.-]+\.woff2", r"docs/manual\.html", r"docs/screenshots/[\w.-]+\.png",
    r"data/[\w-]+\.js", r"data/newsstand/[\w-]+\.js", r"infographics/[\w-]+\.html", r"notes/images/[\w-]+\.(?:png|jpg)", r"windows/(?:bridge\.js|app\.ico)")]
TARGETS = {"youtube": ("지금 업데이트", "업데이트 시작…"), "retry": ("실패한 것 다시 수집", "실패한 채널 다시 수집 시작…"),
           "rebuild": ("다시 읽기", "저장된 파일 다시 읽는 중…"), "subs": ("자막 다시 받기", "자막 다시 받는 중…")}
ID = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
FRAME = """<script>document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[href]");
if(a&&/^https?:/.test(a.href)){e.preventDefault();parent===window?0:parent.postMessage({galleryLink:a.href},"*")}},true)</script>"""


def python():
    """까만 창이 있는 쪽 python.exe. 창 없는 pythonw.exe로 부르면 그 아래 curl마다 창이 번쩍인다"""
    p = sys.executable
    if WIN and os.path.basename(p).lower() == "pythonw.exe":
        q = os.path.join(os.path.dirname(p), "python.exe")
        return q if os.path.exists(q) else p
    return p


def env():
    return dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1", PATH=os.pathsep.join([d for d in osdep.tool_dirs() if os.path.isdir(d)] + [os.environ.get("PATH", "")]))


class Gallery:
    """실행 상태와 할 일. 화면은 server가, 일은 이 클래스가 맡는다"""
    def __init__(self, root=ROOT, schedule=None):
        self.root, self.data = root, os.path.join(root, "data")
        self.schedule = schedule               # 예약 등록·해제 함수 (켤지) → 등록됐나. 윈도우가 아니면 None
        self.lines = {k: threading.Lock() for k in ("db", "market", "admin")}  # 같은 종류의 일은 한 번에 하나씩 (맥 앱의 대기줄 셋)
        self.lock = threading.Lock()
        self.pages = set()                     # 열려 있는 창마다 하나씩 있는 알림 줄
        self.state = {"busy": False, "target": "", "automatic": False, "text": "준비됨"}
        self.mine = False                      # 앱에서 누른 업데이트가 도는 중
        self.scheduled = False
        self.stamp = self._stamp()
        self.empty_since = None
        os.makedirs(self.data, exist_ok=True)

    # ------------------------------------------------------------ 화면에 알리기
    def tell(self, event, value):
        with self.lock:
            for q in self.pages:
                q.put((event, value))

    def set(self, **kw):
        with self.lock:
            new = dict(self.state, **kw)
            if new == self.state:
                return
            self.state = new
        self.tell("state", new)

    def info(self):
        s, last = self.settings(), self._json("last_update.json")
        at = str(last.get("ran_at") or "")
        import tasks
        return {"last": "마지막 업데이트 %s (%s)" % (at[5:16].replace("T", " "), "자동" if last.get("source") == "schedule" else "수동") if len(at) >= 16 else "",
                "schedule": self.scheduled, "times": " · ".join(tasks.times(s)), "claude": bool(osdep.tool("claude")), "ytdlp": bool(osdep.tool("yt-dlp"))}

    def reload(self):
        self.stamp = self._stamp()
        self.tell("info", self.info())
        self.tell("reload", {})

    # ------------------------------------------------------------ 파일
    def _json(self, name):
        try:
            with open(os.path.join(self.data, name), encoding="utf-8") as f:
                v = json.load(f)
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def settings(self):
        try:
            with open(os.path.join(self.root, "settings.json"), encoding="utf-8") as f:
                v = json.load(f)
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def _stamp(self):
        try:
            return os.path.getmtime(os.path.join(self.data, "gallery-data.js"))
        except OSError:
            return None

    # ------------------------------------------------------------ 스크립트
    def script(self, name, args, payload=None):
        """(성공, 표준출력)"""
        try:
            r = subprocess.run([python(), os.path.join(self.root, "scripts", name)] + args, input=payload if payload is not None else b"",
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.root, env=env(), **HIDE)
        except OSError:
            return False, b""
        return r.returncode == 0, r.stdout

    def ask(self, line, name, args, payload, error):
        with self.lines[line]:
            _, out = self.script(name, args, json.dumps(payload, ensure_ascii=False).encode())
        try:
            return json.loads(out)
        except ValueError:
            return {"ok": False, "error": error}

    def handle(self, msg):
        """화면이 보낸 요청 하나 → {cb: 부를 함수, args: [...]}. 모르는 요청이면 None"""
        act, payload = msg.get("action"), msg.get("payload")
        if act in ("market", "admin", "note", "leave"):
            req = msg.get("req")
            if type(req) not in (int, float) or not isinstance(payload, dict):
                return None
            name, cb, line, error = {"market": ("market.py", "onMarketData", "market", "시세를 받지 못했어요"), "admin": ("admin.py", "onAdminData", "admin", "관리 작업을 하지 못했어요"),
                                     "note": ("db.py", "onNoteSaved", "db", "저장하지 못했어요"), "leave": ("db.py", "onLeaveSaved", "db", "저장하지 못했어요")}[act]
            return {"cb": cb, "args": [req, self.ask(line, name, [act] if line == "db" else ["--json"], payload, error)]}
        if act in ("watch", "like"):
            if not isinstance(msg.get("id"), str) or not ID.match(msg["id"]):
                return None
            on = msg.get("on") is True
            with self.lines["db"]:
                ok, _ = self.script("db.py", [act, msg["id"], "on" if on else "off"])
            return {"cb": "onWatchSaved" if act == "watch" else "onLikeSaved", "args": [msg["id"], ok, on]}
        if act == "update":
            if msg.get("target") not in TARGETS:
                return None
            self.update(msg["target"])
            return {"ok": True}
        if act == "schedule":  # 관리 탭에서 켜짐·시각을 저장한 뒤
            self.apply_schedule()
            return {"ok": True}
        if act == "app":
            return self.menu(msg)
        return None

    def menu(self, msg):
        what = msg.get("what")
        if what == "open":
            url = msg.get("url")
            if not isinstance(url, str) or not re.match(r"^https?://[^\s\"<>^`{|}\\]+$", url):
                return None
            import webbrowser
            webbrowser.open(url)
        elif what == "channels":
            path = os.path.join(self.root, "channels.md")
            subprocess.Popen(["notepad.exe", path]) if WIN else osdep.open_file(path)
        elif what == "folder":
            osdep.open_file(self.root)
        elif what == "log":
            for n in ("app-update.log", "fetch.log", "schedule.log"):
                if os.path.exists(os.path.join(self.data, n)):
                    osdep.open_file(os.path.join(self.data, n))
                    break
            else:
                self.set(text="아직 업데이트 기록이 없어요.")
        elif what == "auto":  # 관리 탭의 '자동 수집 켜기'와 같은 값을 바꾼다
            self.ask("admin", "admin.py", ["--json"], {"op": "save", "values": {"auto_update": msg.get("on") is True}}, "")
            self.apply_schedule()
        else:
            return None
        return {"ok": True}

    # ------------------------------------------------------------ 자동 수집 예약
    def apply_schedule(self):
        s = self.settings()
        on = s.get("auto_update", True) is not False
        if self.schedule:
            try:
                self.scheduled = self.schedule(on, s)
                import tasks
                self.set(text="자동 수집 시각: " + " · ".join(tasks.times(s)) if self.scheduled else "자동 수집 꺼짐")
            except Exception as e:  # noqa: BLE001
                self.scheduled = False
                self.set(text="⚠ 자동 실행을 등록하지 못했어요: %s" % e)
        self.tell("info", self.info())

    # ------------------------------------------------------------ 지금 업데이트
    def update(self, target):
        with self.lock:
            if self.state["busy"]:
                return
            self.mine = True
            self.state = dict(self.state, busy=True, automatic=False, target=target, text=TARGETS[target][1])
            now = self.state
        self.tell("state", now)
        threading.Thread(target=self._update, args=(target,), daemon=True).start()

    def _update(self, target):
        code, last = -1, ""
        try:
            with open(os.path.join(self.data, "app-update.log"), "a", encoding="utf-8") as log:
                log.write("\n===== %s %s =====\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), TARGETS[target][0]))
                with subprocess.Popen([python(), os.path.join(self.root, "scripts", "update.py"), "--source", "app", "--target", target],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.root, env=env(), encoding="utf-8", errors="replace", **HIDE) as p:
                    for line in p.stdout:
                        log.write(line)
                        log.flush()
                        last = re.sub(r"^\[[^\]]+\]\s*", "", line.strip()) or last
                        self.set(text=last)
                code = p.returncode
        except OSError as e:
            last = "실행하지 못했어요: %s" % e
        self.mine = False
        self.set(busy=False, target="", text=last if code == 0 or last.startswith("⚠") else "⚠ %s · 더보기 → 업데이트 기록 보기" % last)
        self.reload()

    def look(self):
        """예약 실행이 도는지, 자료가 새로 만들어졌는지 살핀다 (3초마다)"""
        if self.mine:
            return
        r = self._json("running.json")
        run = False
        try:
            run = osdep.alive(r["pid"])
        except (KeyError, TypeError, ValueError):
            pass
        if run != self.state["automatic"]:
            self.set(busy=run, automatic=run, target=str(r.get("target") or "youtube") if run else "", text="자동 업데이트 실행 중…" if run else "자동 업데이트 끝")
            if not run:
                self.reload()
        elif not run and self._stamp() != self.stamp:
            self.reload()

    def idle(self, now):
        """창이 없는 채로 있어야 할 만큼 있었나. 업데이트가 도는 동안에는 끝내지 않는다"""
        with self.lock:
            if self.pages or self.mine:
                self.empty_since = None
                return False
        if self.empty_since is None:
            self.empty_since = now
        return now - self.empty_since > IDLE


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "DailyGallery", ""

    def log_message(self, *_):
        pass

    def reply(self, code, body=b"", kind="text/plain; charset=utf-8", head=()):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("X-Frame-Options", "SAMEORIGIN"), ("Cross-Origin-Resource-Policy", "same-origin"), *head):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def known(self):
        """이 앱의 창이 보낸 요청인가"""
        s = self.server
        if self.headers.get("Host") != s.host or self.headers.get("Origin") not in (None, "http://" + s.host):
            return False
        m = re.search(r"(?:^|;\s*)dg=([\w-]+)", self.headers.get("Cookie") or "")
        return bool(m) and hmac.compare_digest(m[1], s.token)

    def do_GET(self):
        url, s = urlsplit(self.path), self.server
        if url.path == "/open":  # 창을 열 때 한 번: 주소의 열쇠를 쿠키로 바꾸고 주소에서는 지운다
            k = (parse_qs(url.query).get("k") or [""])[0]
            if self.headers.get("Host") == s.host and hmac.compare_digest(k.encode(), s.token.encode()):
                return self.reply(302, head=(("Location", "/index.html"), ("Set-Cookie", "dg=%s; Path=/; HttpOnly; SameSite=Strict" % s.token)))
            return self.reply(403, "열쇠가 맞지 않아요".encode())
        if not self.known():
            return self.reply(403, "이 창은 오래됐어요. 창을 닫고 '데일리 갤러리'를 다시 열어 주세요.".encode())
        if url.path == "/app/events":
            return self.events()
        self.file(unquote(url.path).lstrip("/") or "index.html")

    do_HEAD = do_GET

    def file(self, rel):
        root = self.server.gallery.root
        path = os.path.join(root, *rel.split("/"))
        if not any(p.fullmatch(rel) for p in PAGES) or os.path.realpath(path) != os.path.join(os.path.realpath(root), *rel.split("/")):
            return self.reply(404, "없는 파일이에요".encode())
        for i in range(20):  # 스크립트가 막 바꿔 끼우는 중이면 잠깐 기다린다
            try:
                with open(path, "rb") as f:
                    body = f.read()
                break
            except FileNotFoundError:
                return self.reply(404, "없는 파일이에요".encode())
            except PermissionError:
                time.sleep(.05)
        else:
            return self.reply(503, "파일을 읽지 못했어요".encode())
        head, top = [], rel.split("/")[0]
        if rel == "index.html" or top in UI or top == "docs" and rel.endswith(".html"):
            if not rel.endswith(".woff2"):
                body = words.fix(body.decode("utf-8")).encode()
        if rel == "index.html":
            body = body.replace(b"<head>", b'<head>\n<link rel="icon" href="windows/app.ico">\n<script src="windows/bridge.js"></script>', 1)
        if top == "infographics":  # 남이 만든 스크립트가 섞여도 앱을 부르지 못하게 따로 가둔다
            head = [("Content-Security-Policy", "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox")]
            body += FRAME.encode()
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".ico": "image/x-icon", ".woff2": "font/woff2"}.get(os.path.splitext(rel)[1]) or mimetypes.guess_type(rel)[0]
        self.reply(200, body, kind + ("; charset=utf-8" if kind.startswith("text/") else ""), head)

    def events(self):
        g, q = self.server.gallery, queue.Queue()
        self.close_connection = True
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream; charset=utf-8"), ("Cache-Control", "no-store"), ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()
        q.put(("state", g.state))
        q.put(("info", g.info()))
        with g.lock:
            g.pages.add(q)
        try:
            while True:
                try:
                    event, value = q.get(timeout=5)
                    self.wfile.write(("event: %s\ndata: %s\n\n" % (event, json.dumps(value, ensure_ascii=False))).encode())
                except queue.Empty:
                    self.wfile.write(b": \n\n")  # 창이 닫혔는지는 써 봐야 안다
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with g.lock:
                g.pages.discard(q)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BODY:
            self.close_connection = True
            return self.reply(413)
        body = self.rfile.read(n)
        if not self.known() or self.headers.get("X-Gallery") != "1" or self.headers.get("Origin") != "http://" + self.server.host:
            return self.reply(403)
        if self.path != "/app/msg":
            return self.reply(404)
        try:
            msg = json.loads(body)
        except ValueError:
            msg = None
        out = self.server.gallery.handle(msg) if isinstance(msg, dict) else None
        if out is None:
            return self.reply(400)
        self.reply(200, json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not WIN  # 윈도우에서 켜 두면 다른 프로그램이 같은 번호를 가로챌 수 있다

    def __init__(self, gallery, port, token=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.gallery, self.token = gallery, token or secrets.token_urlsafe(32)
        self.host = "127.0.0.1:%d" % self.server_address[1]
        self.url = "http://%s/open?k=%s" % (self.host, self.token)

    def server_bind(self):
        if WIN:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):  # 창을 닫으며 끊긴 연결은 오류가 아니다
            super().handle_error(request, client_address)


def bind(gallery, ports=PORTS):
    for p in list(ports) + [0]:
        try:
            return Server(gallery, p)
        except OSError:
            continue
    raise RuntimeError("프로그램을 열 자리(포트)를 찾지 못했어요")
