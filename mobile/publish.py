#!/usr/bin/env python3
"""데일리 갤러리 모바일 — 맥의 data/를 암호화해 GitHub Pages에 올린다. 폰은 열쇠로 풀어서 본다.

  python3 mobile/publish.py                지금 한 번 올리기
  python3 mobile/publish.py --phone        폰에 연결할 QR 코드 보기
  python3 mobile/publish.py --auto on      맥을 켜면(깨면) 올리고 30분마다 반복, 폰에서 누른 것은 5분마다 확인 (끄기: off)
  python3 mobile/publish.py --token        폰에서 아이디어·관심종목을 추가할 수 있게 GitHub 토큰 넣기
  python3 mobile/publish.py --new-key      열쇠 바꾸기 (예전 QR·폰은 더 못 봄)

- 표준 라이브러리와 macOS에 있는 것만 써요. 기존 앱의 코드와 데이터는 고치지 않아요.
- 저장소가 공개라서 자료는 모두 암호화해요(AES-256-CBC + HMAC-SHA256). 열쇠(mobile/.key)는 맥과 폰에만 있어요.
- 올리는 것은 payloads()에 적힌 것뿐이에요. API 키, DB, 내 성과·순자산, 플래너는 올리지 않아요.
- 저장소에는 늘 커밋 하나만 남겨요(덮어쓰기). 지난 자료가 쌓이지 않아요.
"""
import argparse
import base64
import ctypes
import fcntl
import getpass
import gzip
import hashlib
import hmac
import json
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(HERE, "web")
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(HERE, ".site")        # 올릴 파일을 모으는 곳 (따로 된 git 저장소)
STATE = os.path.join(HERE, ".state.json")
KEY_FILE = os.path.join(HERE, ".key")
AGENT = "local.dailygallery.mobile"
AGENT_FILE = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % AGENT)
APP_FILES = ("topics.js", "index.html", "app.css", "app.js", "sw.js", "brief.html", "manifest.webmanifest",
             "icon-180.png", "icon-192.png", "icon-512.png", "README.md")
KEEP_DAYS = 14   # 지난 신문·인포그래픽을 폰에서 볼 수 있는 날수
EVERY = 1800     # 새 시세를 받아 올리는 간격(초)
TICK = 300       # 폰에서 누른 것이 있는지 보는 간격(초)
TICK_STATE = os.path.join(HERE, ".tick.json")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------------ 데이터 읽기
class NotReady(Exception):
    pass


_cache = {}
_cache_lock = threading.Lock()


def load_js(rel):
    """`window.X = {...};` 또는 `...window.__newsstand({...})` 파일에서 JSON만 꺼낸다. 파일이 바뀔 때만 다시 읽는다."""
    path = os.path.join(DATA, rel)
    try:
        st = os.stat(path)
    except OSError:
        raise NotReady("%s 파일이 아직 없어요" % rel)
    stamp = (st.st_mtime_ns, st.st_size)
    with _cache_lock:
        old = _cache.get(rel)
    if old and old[0] == stamp:
        return old[1]
    with open(path, encoding="utf-8") as f:
        text = f.read()
    start = re.search(r"(?:=|__newsstand\()\s*(?=[\[{])", text)
    try:
        if not start:
            raise ValueError("no json")
        value, _ = json.JSONDecoder().raw_decode(text, start.end())
    except ValueError:
        if old:  # 맥 앱이 쓰는 중일 수 있으니 지난 값을 그대로
            return old[1]
        raise NotReady("%s 파일을 읽지 못했어요" % rel)
    with _cache_lock:
        _cache[rel] = (stamp, value)
    return value


def pick(src, keys):
    return {k: src[k] for k in keys if src.get(k) is not None}


def thin(points, limit=60):
    """작은 선 그래프용으로 점을 줄인다. 마지막 점은 꼭 남긴다."""
    pts = [p for p in (points or []) if p is not None]
    if len(pts) <= limit:
        return pts
    step = (len(pts) - 1) / (limit - 1)
    return [pts[round(i * step)] for i in range(limit)]


def market():
    m = load_js("market-data.js")
    quotes = {}
    for sym, q in (m.get("quotes") or {}).items():
        row = pick(q, ("p", "pc", "ch", "chp", "hi", "lo", "h52", "l52", "cur", "sk"))
        row["sp"] = thin(q.get("sp"))
        quotes[sym] = row
    conf = m.get("config") or {}
    sig = m.get("signals") or {}
    names = sig.get("names") or {}
    signals = {}
    for sym, it in (sig.get("items") or {}).items():
        found = [g.get("code") for g in (it.get("sig") or []) if g.get("now")]  # 지금 살아 있는 신호만
        if found:
            signals[sym] = [(names.get(c) or [c])[0] for c in found]
    crypto = m.get("crypto") or {}
    return {
        "updated_at": m.get("updated_at"),
        "fetched_at": m.get("fetched_at"),
        "quotes": quotes,
        "config": pick(conf, ("indices_kr", "indices_us", "indices_global", "rates_us", "rates_other",
                              "fx", "cmdty", "crypto", "futures_kr", "watch")),
        "kr_rates": [pick(r, ("n", "v", "bp", "sp")) for r in ((m.get("kr_rates") or {}).get("items") or [])],
        "breadth": m.get("kr_breadth") or {},
        "crypto": pick(crypto, ("up", "down", "flat", "gainers", "losers", "kimchi")),
        "news": m.get("news") or [],
        "brief": m.get("brief") or {},
        "morning": m.get("morning") or {},
        "signals": signals,
    }


FEED_KEYS = ("id", "kind", "channel", "title", "url", "published", "date", "one_liner", "tags", "watched", "liked")


def feed():
    """(목록 + 최근 글 본문, 나머지 본문). 나머지는 오래된 글을 열 때만 받는다."""
    g = load_js("gallery-data.js")
    rows = [v for v in (g.get("videos") or []) if v.get("status") == "done"]
    rows.sort(key=lambda v: v.get("published") or v.get("date") or "", reverse=True)
    marks = {}
    for k, f in (("watched", "watched.js"), ("liked", "liked.js")):  # 목록보다 이 두 파일이 더 새것이다
        try:
            marks[k] = load_js(f)
        except NotReady:
            pass
    items, rest = [], {}
    for i, v in enumerate(rows):
        row = pick(v, FEED_KEYS)
        for k, ids in marks.items():
            row[k] = v["id"] in ids
        if i < 40:
            row["html"] = v.get("html") or ""
        else:
            rest[v["id"]] = v.get("html") or ""
        items.append(row)
    return {"built_at": g.get("built_at"), "items": items}, rest


def newspaper(day):
    n = load_js("newsstand/%s.js" % day)

    def art(a):
        row = pick(a, ("title", "title_orig", "source", "url", "t"))
        row["related"] = [pick(r, ("title", "title_orig", "source", "url")) for r in (a.get("related") or [])[:4]]
        return row

    return {
        "date": day, "no": n.get("no"), "built_at": n.get("built_at"),
        "front": [art(a) for a in n.get("front") or []],
        "sections": [{"key": s.get("key"), "name": s.get("name"), "items": [art(a) for a in s.get("items") or []]}
                     for s in n.get("sections") or []],
        "trends": [{"term": t.get("term"), "term_orig": t.get("term_orig"), "traffic": t.get("traffic"),
                    "news": [pick(a, ("title", "title_orig", "source", "url")) for a in (t.get("news") or [])[:3]]}
                   for t in n.get("trends") or []],
    }


def notes():
    keys = ("id", "text", "quote", "status", "remind_on", "created_at", "source_type", "source_id", "source_title", "source_url")
    return {"items": [dict(pick(n, keys), text=n.get("text") or "(이미지)") for n in load_js("notes.js")]}  # 이미지는 폰으로 보내지 않는다


def todo():
    """플래너의 주간 할 일. 4주 전 월요일부터 앞으로 적어 둔 것까지"""
    today = date.today()
    since = (today - timedelta(days=today.weekday() + 28)).isoformat()
    items = [dict(pick(t, ("text", "due", "week", "done", "order")), id=tid) for tid, t in load_js("leave-data.js").items()
             if tid.startswith("t_") and t.get("text") and not t.get("deleted") and (t.get("due") or t.get("week") or "") >= since]
    return {"since": since, "items": items}


def payloads():
    """폰에 보낼 것 전부: {파일 이름: 내용}. 아직 없는 자료는 건너뛴다."""
    out = {}

    def add(name, make):
        try:
            out[name] = make()
        except NotReady as e:
            log("건너뜀 %s: %s" % (name, e))

    add("market", market)
    add("notes", notes)
    add("todo", todo)
    add("names", lambda: {"items": load_js("market-names.js")})  # 종목 찾기용 이름 목록
    try:
        out["feed"], out["bodies"] = feed()
    except NotReady as e:
        log("건너뜀 feed: %s" % e)
    try:
        idx = load_js("newsstand-index.js")
        dates = sorted(d for d in (idx.get("dates") or []) if DATE_RE.match(d))[-KEEP_DAYS:]
        for d in dates:
            add("news-" + d, lambda d=d: newspaper(d))
        dates = [d for d in dates if "news-" + d in out]
        if dates:  # 가장 새 신문은 날짜 목록과 함께 'news'로
            out["news"] = dict(out.pop("news-" + dates[-1]), dates=dates)
    except NotReady as e:
        log("건너뜀 news: %s" % e)
    try:
        briefs = []
        for r in (load_js("gallery-data.js").get("infographics") or []):
            d = r.get("date") or ""
            path = os.path.join(ROOT, "infographics", d + ".html")
            if len(briefs) < KEEP_DAYS and DATE_RE.match(d) and os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    out["brief-" + d] = {"html": f.read()}
                briefs.append({"date": d})
        out["briefs"] = {"items": briefs}
    except NotReady:
        pass
    return out


# ------------------------------------------------------------------ 암호화
MAGIC = b"DGM1"
SALT = b"daily-gallery-mobile"


def derive(key, info):  # HKDF-SHA256, 32바이트
    return hmac.new(hmac.new(SALT, key, hashlib.sha256).digest(), info + b"\x01", hashlib.sha256).digest()


def aes_cbc(key, iv, data):
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    buf, moved = ctypes.create_string_buffer(len(data) + 16), ctypes.c_size_t(0)
    # CCCrypt(kCCEncrypt, kCCAlgorithmAES, kCCOptionPKCS7Padding, …)
    rc = lib.CCCrypt(ctypes.c_uint32(0), ctypes.c_uint32(0), ctypes.c_uint32(1), key, ctypes.c_size_t(len(key)), iv,
                     data, ctypes.c_size_t(len(data)), buf, ctypes.c_size_t(len(buf)), ctypes.byref(moved))
    if rc != 0:
        raise RuntimeError("암호화하지 못했어요 (%d)" % rc)
    return buf.raw[:moved.value]


def seal(key, name, plain):
    """MAGIC + iv(16) + 암호문 + 확인값(32). 파일 이름도 확인값에 넣어 파일끼리 바꿔치기하지 못하게 한다."""
    iv = secrets.token_bytes(16)
    body = MAGIC + iv + aes_cbc(derive(key, b"enc"), iv, gzip.compress(plain, 9, mtime=0))
    return body + hmac.new(derive(key, b"mac"), name.encode() + b"\0" + body, hashlib.sha256).digest()


def read_key(renew=False):
    """열쇠 32바이트. 없으면 새로 만든다."""
    if not renew and os.path.exists(KEY_FILE):
        with open(KEY_FILE, encoding="ascii") as f:
            text = f.read().strip()
        key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        if len(key) != 32:
            raise RuntimeError("mobile/.key 파일이 이상해요. --new-key로 새로 만드세요")
        return key
    key = secrets.token_bytes(32)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(key_text(key) + "\n")
    return key


def key_text(key):
    return base64.urlsafe_b64encode(key).decode().rstrip("=")


# ------------------------------------------------------------------ 올릴 파일 만들기
def build(site, key, old, items):
    """site 폴더를 채우고 {이름: 내용 지문}을 돌려준다. 내용이 그대로인 파일은 다시 암호화하지 않는다."""
    box = os.path.join(site, "d")
    os.makedirs(box, exist_ok=True)
    for f in APP_FILES:
        source = os.path.join(ROOT, "newsstand", f) if f == "topics.js" else os.path.join(WEB, f)
        shutil.copyfile(source, os.path.join(site, f))
    open(os.path.join(site, ".nojekyll"), "w").close()
    mark = hashlib.sha256(b"mark" + key).hexdigest()  # 열쇠가 바뀌면 모두 다시
    new = {}
    for name, value in items.items():
        plain = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        new[name] = hashlib.sha256(mark.encode() + plain).hexdigest()
        path = os.path.join(box, name + ".bin")
        if old.get(name) != new[name] or not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(seal(key, name, plain))
    for f in os.listdir(box):
        if f[:-4] not in new:
            os.remove(os.path.join(box, f))
    return new


def check_site(site):
    """올리기 직전 확인: 정해진 앱 파일과 암호화된 파일 말고는 아무것도 없어야 한다."""
    for base, dirs, files in os.walk(site):
        if ".git" in dirs:
            dirs.remove(".git")
        for f in files:
            rel = os.path.relpath(os.path.join(base, f), site)
            if rel in APP_FILES or rel == ".nojekyll":
                continue
            if re.match(r"^d/[a-z]+(-\d{4}-\d{2}-\d{2})?\.bin$", rel):
                with open(os.path.join(site, rel), "rb") as fh:
                    if fh.read(4) == MAGIC:
                        continue
            raise RuntimeError("올리면 안 되는 파일이 있어 멈췄어요: %s" % rel)


# ------------------------------------------------------------------ GitHub
def repo_name(which="repo"):
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        name = json.load(f)[which]
    if not re.match(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", name):
        raise RuntimeError("config.json의 저장소 이름은 '계정/저장소' 모양이어야 해요")
    return name


def page_url():
    owner, name = repo_name().split("/")
    return "https://%s.github.io/%s/" % (owner.lower(), name)


def remote_url():
    return "git@github.com:%s.git" % repo_name()


def git(*args, check=True, cwd=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=15")
    p = subprocess.run(["git", "-C", cwd or SITE, "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180, env=env)
    if check and p.returncode:
        raise RuntimeError("git %s: %s" % (args[0], p.stdout.decode("utf-8", "replace").strip()[-300:]))
    return p


SENT = "refs/sent/main"  # 마지막으로 올리는 데 성공한 커밋


def push():
    """커밋 하나로 덮어써서 올린다. 바뀐 것이 없으면 올리지 않는다."""
    check_site(SITE)
    if not os.path.isdir(os.path.join(SITE, ".git")):
        git("init", "-q", "-b", "main")
    owner = repo_name().split("/")[0]
    # 공개 저장소의 커밋에 개인 메일 주소가 남지 않게
    git("config", "user.name", owner)
    git("config", "user.email", owner + "@users.noreply.github.com")
    git("add", "-A")
    first = git("rev-parse", "-q", "--verify", "HEAD", check=False).returncode != 0
    if first or git("diff", "--cached", "--quiet", check=False).returncode:
        msg = "데일리 갤러리 모바일\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
        git("commit", "-q", "-m", msg, *([] if first else ["--amend", "--reset-author"]))
    head = git("rev-parse", "HEAD").stdout.strip()
    if git("rev-parse", "-q", "--verify", SENT, check=False).stdout.strip() == head:
        return False
    for wait in (0, 15, 45):  # 막 깨어나서 인터넷이 아직일 수 있다
        time.sleep(wait)
        try:
            git("push", "-q", "--force", remote_url(), "main")
            break
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            err = e
    else:
        raise err
    git("update-ref", SENT, "HEAD")
    git("reflog", "expire", "--expire=now", "--all")
    git("prune", "--expire=now")
    return True


# ------------------------------------------------------------------ 실행
def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def refresh_market():
    """맥 앱과 같은 통로로 시세를 새로 받는다(방금 받았으면 그대로). 실패해도 있는 자료를 올린다."""
    try:
        p = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "scripts", "market.py"), "--json"],
                           input=b'{"op":"refresh"}', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=ROOT, timeout=150)
        res = json.loads(p.stdout.decode("utf-8") or "{}")
        if not res.get("ok"):
            log("시세를 새로 받지 못했어요: %s" % res.get("error"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        log("시세를 새로 받지 못했어요: %s" % type(e).__name__)


def publish(refresh=True, tick=False):
    with open(os.path.join(HERE, ".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            if not tick:
                log("이미 올리는 중이에요")
            return 0
        if os.path.exists(QR_FILE) and time.time() - os.path.getmtime(QR_FILE) > 600:
            os.remove(QR_FILE)  # 다 쓴 QR 그림은 치운다
        import inbox
        state, key = inbox.load(TICK_STATE, {}), read_key()
        due = time.time() - state.get("full", 0) >= EVERY - 30
        news = False
        if os.path.exists(inbox.TOKEN):
            try:
                news = inbox.collect(key, state)
                state["reach"] = True
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                if state.get("reach", True):  # 인터넷이 없는 동안 같은 말을 되풀이하지 않게
                    log("폰에서 온 것을 확인하지 못했어요: %s" % e)
                state["reach"] = False
        try:  # 맥에서 할 일을 고쳤으면 30분을 기다리지 않는다
            mark = hashlib.sha256(json.dumps(todo(), sort_keys=True).encode()).hexdigest()
            news, state["todo"] = news or mark != state.get("todo"), mark
        except NotReady:
            pass
        if tick and not due and not news:
            inbox.save(TICK_STATE, state)
            try:
                if push():  # 지난번에 못 올린 것이 있으면
                    log("밀린 것을 올렸어요")
            except (RuntimeError, subprocess.TimeoutExpired):
                pass
            return 0
        if refresh and (due or not tick):
            state["full"] = time.time()
            refresh_market()
        inbox.save(TICK_STATE, state)
        try:
            with open(STATE, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}
        items = payloads()
        items["cfg"] = inbox.phone_config() or {}
        new = build(SITE, key, old, items)
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(new, f)
        try:
            sent = push()
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            log("올리지 못했어요: %s" % e)
            return 1
        log("올렸어요 (%d개 중 %d개 바뀜)" % (len(new), sum(old.get(k) != v for k, v in new.items())) if sent else "바뀐 것이 없어요")
    return 0


QR_FILE = os.path.join(HERE, ".qr.png")


def phone():
    """폰 카메라로 찍을 QR을 화면에 띄운다. 열쇠는 주소의 # 뒤에 있어서 GitHub로 전송되지 않는다."""
    path = QR_FILE
    js = """ObjC.import('AppKit'); ObjC.import('CoreImage');
      var text = $.NSString.alloc.initWithDataEncoding($.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile, $.NSUTF8StringEncoding);
      var f = $.CIFilter.filterWithName('CIQRCodeGenerator');
      f.setValueForKey(text.dataUsingEncoding($.NSUTF8StringEncoding), 'inputMessage'); f.setValueForKey('M', 'inputCorrectionLevel');
      var img = f.outputImage.imageByApplyingTransform($.CGAffineTransformMakeScale(12, 12));
      var rep = $.NSBitmapImageRep.alloc.initWithCIImage(img);
      rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $()).writeToFileAtomically('%s', true);""" % path
    open(path, "wb").close()
    os.chmod(path, 0o600)
    subprocess.run(["osascript", "-l", "JavaScript", "-e", js], input=(page_url() + "#k=" + key_text(read_key())).encode(),
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["open", path], check=True)
    print("QR 코드를 화면에 띄웠어요. 폰 카메라로 찍어 주세요. 이 QR이 곧 열쇠라서 남에게 보여 주거나 보내지 마세요.")
    return 0


def can_write(repo, token):
    """토큰으로 저장소에 쓸 수 있는지. 어디에도 연결되지 않는 조각(blob) 하나를 만들어 보는 것이라 파일이나 커밋은 생기지 않는다."""
    req = urllib.request.Request("https://api.github.com/repos/%s/git/blobs" % repo, data=b'{"content":"ok"}', method="POST", headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "gallery-mobile"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 201
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return False
        raise


def set_token():
    """폰이 동작을 보낼 때 쓸 토큰. 보관함 저장소 하나에만 쓸 수 있는 것인지 확인하고 받는다."""
    import inbox
    box = repo_name("inbox")
    print("%s 저장소 하나만 고르고 Contents를 Read and write로 한 토큰이 필요해요." % box)
    token = getpass.getpass("토큰을 붙여 넣고 Enter (화면에는 안 보여요): ").strip()
    if not re.match(r"^github_pat_[A-Za-z0-9_]{30,}$", token):
        print("fine-grained 토큰(github_pat_…)이 아니에요. 모든 저장소에 닿는 예전 방식 토큰은 받지 않아요.", file=sys.stderr)
        return 1
    try:
        if not can_write(box, token):
            raise ValueError("이 토큰으로는 %s에 쓸 수 없어요. 저장소를 골랐는지, Contents를 Read and write로 했는지 확인해 주세요." % box)
        if can_write(repo_name(), token):
            raise ValueError("토큰이 다른 저장소에도 쓸 수 있어요. Only select repositories에서 %s만 골라 다시 만들어 주세요." % box)
    except urllib.error.HTTPError as e:
        print("GitHub이 거절했어요(%d). 토큰을 끝까지 복사했는지 확인해 주세요." % e.code, file=sys.stderr)
        return 1
    except (ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1
    if not inbox.head():
        print("%s 저장소가 비어 있거나 main 브랜치가 없어요. --add-readme로 만들었는지 확인해 주세요." % box, file=sys.stderr)
        return 1
    fd = os.open(inbox.TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(token + "\n")
    print("확인했어요. 폰에 알려 주려고 한 번 올릴게요.")
    return publish(refresh=False)


def auto(on):
    target = "gui/%d" % os.getuid()
    subprocess.run(["launchctl", "bootout", "%s/%s" % (target, AGENT)], stderr=subprocess.DEVNULL)
    if not on:
        if os.path.exists(AGENT_FILE):
            os.remove(AGENT_FILE)
        print("자동으로 올리기를 껐어요.")
        return 0
    os.makedirs(os.path.dirname(AGENT_FILE), exist_ok=True)
    out = os.path.join(HERE, "publish.log")
    with open(AGENT_FILE, "wb") as f:
        plistlib.dump({
            "Label": AGENT, "WorkingDirectory": ROOT, "ProcessType": "Background",
            "ProgramArguments": ["/usr/bin/python3", os.path.join(HERE, "publish.py"), "--tick"],
            "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
            "RunAtLoad": True, "StartInterval": TICK,  # 자는 동안 지나간 차례는 깨어날 때 한 번 돈다
            "StandardOutPath": out, "StandardErrorPath": out,
        }, f)
    for wait in (0, 1, 3):  # 방금 내린 작업이 정리되는 동안은 등록이 거절될 수 있다
        time.sleep(wait)
        p = subprocess.run(["launchctl", "bootstrap", target, AGENT_FILE], stderr=subprocess.PIPE)
        if p.returncode == 0:
            print("맥을 켜면 올리고 30분마다 반복해요. 폰에서 누른 것은 5분마다 확인해요. 지금 첫 번째를 시작했어요.")
            return 0
    print("등록하지 못했어요: %s" % p.stderr.decode("utf-8", "replace").strip(), file=sys.stderr)
    return 1


def main():
    ap = argparse.ArgumentParser(description="데일리 갤러리 모바일 올리기")
    ap.add_argument("--phone", action="store_true", help="폰에 연결할 QR 코드 보기")
    ap.add_argument("--auto", choices=("on", "off"), help="맥을 켜면 올리고 30분마다 반복 / 끄기")
    ap.add_argument("--new-key", action="store_true", help="열쇠를 바꾸고 전부 다시 올리기")
    ap.add_argument("--token", action="store_true", help="폰에서 추가할 수 있게 GitHub 토큰 넣기")
    ap.add_argument("--tick", action="store_true", help="(자동 실행용) 할 일이 있을 때만 올리기")
    ap.add_argument("--no-refresh", action="store_true", help="시세를 새로 받지 않고 있는 것만 올리기")
    a = ap.parse_args()
    if a.phone:
        return phone()
    if a.token:
        return set_token()
    if a.auto:
        return auto(a.auto == "on")
    if a.new_key:
        read_key(renew=True)
    return publish(refresh=not a.no_refresh, tick=a.tick)


if __name__ == "__main__":
    sys.modules["publish"] = sys.modules["__main__"]  # inbox.py가 같은 것을 쓰게
    sys.exit(main())
