"""폰에서 누른 동작을 받아 맥 앱에 반영한다 (publish.py가 부른다).

폰 → 비공개 저장소(config.json의 inbox)에 암호화한 파일 하나 = 동작 하나 → 맥이 가져와 확인하고 반영 → 저장소에서 지움.
- 확인값(HMAC)이 맞는 것만, 아래 OPS에 있는 동작만 받는다. 저장은 맥 앱과 같은 scripts/db.py · market.py가 한다.
- 반영한 동작의 번호를 .done.json에 남겨서 같은 동작이 두 번 들어가지 않게 하고, 결과를 폰에도 알려 준다.
"""
import ctypes
import gzip
import hashlib
import hmac
import json
import os
import re
import subprocess
import time
import zlib
from datetime import date

import publish as pub

DONE = os.path.join(pub.HERE, ".done.json")
TOKEN = os.path.join(pub.HERE, ".token")
WORK = os.path.join(pub.HERE, ".inbox")
FILE_RE = re.compile(r"^act-(\d{13}-[0-9a-f]{8})\.bin$")
VIDEO_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
TODO_RE = re.compile(r"^t_[A-Za-z0-9_]{1,40}$")
SYMBOL_RE = re.compile(r"^[A-Za-z0-9.^=\-]{1,24}$")
MAX_BYTES, MAX_FILES = 64 * 1024, 200


def unseal(key, name, blob):
    """publish.seal의 반대. 하나라도 이상하면 ValueError."""
    if len(blob) < 68 or blob[:4] != pub.MAGIC:
        raise ValueError("모양이 달라요")
    body, tag = blob[:-32], blob[-32:]
    want = hmac.new(pub.derive(key, b"mac"), name.encode() + b"\0" + body, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError("확인값이 달라요")
    ct, k = body[20:], pub.derive(key, b"enc")
    buf, moved = ctypes.create_string_buffer(len(ct) + 16), ctypes.c_size_t(0)
    rc = ctypes.CDLL("/usr/lib/libSystem.B.dylib").CCCrypt(
        ctypes.c_uint32(1), ctypes.c_uint32(0), ctypes.c_uint32(1), k, ctypes.c_size_t(len(k)), body[4:20],
        ct, ctypes.c_size_t(len(ct)), buf, ctypes.c_size_t(len(buf)), ctypes.byref(moved))
    if rc != 0:
        raise ValueError("풀지 못했어요")
    try:
        d = zlib.decompressobj(31)
        out = d.decompress(buf.raw[:moved.value], 1024 * 1024)
        if d.unconsumed_tail:
            raise ValueError("너무 커요")
        return out
    except (zlib.error, gzip.BadGzipFile):
        raise ValueError("압축이 깨졌어요")


# ------------------------------------------------------------------ 동작 반영
def run(script, args, payload=None):
    p = subprocess.run(["/usr/bin/python3", os.path.join(pub.ROOT, "scripts", script)] + args,
                       input=json.dumps(payload).encode() if payload is not None else b"",
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=pub.ROOT, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def text(a, k, n):
    v = a.get(k)
    return v[:n] if isinstance(v, str) else ""


def do_note(a):
    keys = (("text", 5000), ("remind_on", 10), ("source_type", 20), ("source_id", 80), ("source_title", 300), ("source_url", 2000), ("quote", 1000))
    req = {k: text(a, k, n) for k, n in keys}
    if len(req["source_url"]) > 300:  # db.py가 300자에서 자르면 깨진 주소가 되니 아예 뺀다
        req["source_url"] = ""
    _, out, _ = run("db.py", ["note"], dict(req, op="add"))
    res = json.loads(out or "{}")
    return "" if res.get("ok") else res.get("error") or "저장하지 못했어요"


def mark(cmd):
    def do(a):
        vid = text(a, "video", 80)
        if not VIDEO_RE.match(vid):
            return "어느 글인지 알 수 없어요"
        code, _, _ = run("db.py", [cmd, vid, "on" if a.get("on") is True else "off"])
        return "" if code == 0 else "그 글을 찾지 못했어요"
    return do


def do_watch(op, already):
    def do(a):
        req = {"op": op, "market": text(a, "market", 2), "symbol": text(a, "symbol", 24), "name": text(a, "name", 30)}
        if req["market"] not in ("kr", "us", "fx", "cr") or not SYMBOL_RE.match(req["symbol"]):
            return "종목을 알아볼 수 없어요"
        _, out, _ = run("market.py", ["--json"], req)
        res = json.loads(out or "{}")
        err = "" if res.get("ok") else str(res.get("error") or "반영하지 못했어요")
        return "" if already in err else err[:200]  # 이미 그 상태면 된 것으로 본다
    return do


def save_todo(req):
    _, out, _ = run("db.py", ["leave"], req)
    res = json.loads(out or "{}")
    return "" if res.get("ok") else str(res.get("error") or "저장하지 못했어요")[:200]


def day_of(a, k):
    """날짜면 date, 비었으면 None. 이상한 값이면 ValueError"""
    v = text(a, k, 10)
    return date.fromisoformat(v) if v else None


def do_todo_add(a):
    words = " ".join(text(a, "text", 120).split())
    try:
        due, week = day_of(a, "due"), day_of(a, "week")
    except ValueError:
        return "날짜를 알아볼 수 없어요"
    if not TODO_RE.match(text(a, "todo", 60)) or not words or bool(due) == bool(week) or (week and week.weekday()):
        return "할 일을 알아볼 수 없어요"
    at = int(a["id"][:13])  # 폰에서 적은 시각 = 적은 순서
    return save_todo({"id": a["todo"], "data": {
        "_id": a["todo"], "_t": int(time.time() * 1000), "text": words, "phase": "week", "done": False, "order": at,
        "due": due.isoformat() if due else None, "week": week.isoformat() if week else None}})


def do_todo_done(a):
    if not TODO_RE.match(text(a, "todo", 60)):
        return "할 일을 알아볼 수 없어요"
    on = a.get("on") is True
    try:
        day = day_of(a, "date") or date.today()
    except ValueError:
        day = date.today()
    return save_todo({"id": a["todo"], "patch": {"done": on, "doneAt": day.isoformat() if on else None}})


OPS = {"note": do_note, "todo-add": do_todo_add, "todo-done": do_todo_done, "seen": mark("watch"), "like": mark("like"),
       "watch-add": do_watch("watch-add", "이미 관심종목에"), "watch-remove": do_watch("watch-remove", "관심종목에 없어요")}


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, value):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def apply(aid, blob, key, done):
    """동작 하나를 반영하고 결과를 done에 적는다. 이미 한 것이면 아무것도 하지 않는다."""
    if any(d[0] == aid for d in done):
        return False
    try:
        a = json.loads(unseal(key, "act-" + aid, blob).decode("utf-8"))
        if not isinstance(a, dict) or a.get("id") != aid or a.get("op") not in OPS:
            raise ValueError("모르는 동작이에요")
    except ValueError as e:  # 다른 열쇠로 만든 것 등. 폰에 알릴 수도 없으니 버린다
        pub.log("폰에서 온 것을 버렸어요: %s" % e)
        return False
    try:
        err = OPS[a["op"]](a)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        err = "맥에서 반영하지 못했어요"
    done.append([aid, err])
    del done[:-5000]
    save(DONE, done)
    pub.log("폰에서 온 %s: %s" % (a["op"], err or "반영했어요"))
    return True


# ------------------------------------------------------------------ 저장소
def inbox_url():
    return "git@github.com:%s.git" % pub.repo_name("inbox")


def head():
    if not os.path.isdir(os.path.join(WORK, ".git")):
        os.makedirs(WORK, exist_ok=True)
        pub.git("init", "-q", cwd=WORK)
    out = pub.git("ls-remote", inbox_url(), "refs/heads/main", cwd=WORK).stdout.decode()
    m = re.search(r"^([0-9a-f]{40})\trefs/heads/main$", out, re.M)
    return m.group(1) if m else ""


def collect(key, state):
    """새로 온 동작을 모두 반영한다. 반영한 것이 있으면 True. state["inbox"]는 마지막으로 비운 상태의 커밋."""
    sha = head()
    if not sha or sha == state.get("inbox"):
        return False
    done, changed = load(DONE, []), False
    for _ in range(4):  # 비우는 사이 폰이 또 보내면 다시 가져와서 이어 간다
        pub.git("fetch", "-q", "--depth", "1", inbox_url(), "refs/heads/main", cwd=WORK)
        base = pub.git("rev-parse", "FETCH_HEAD", cwd=WORK).stdout.decode().strip()
        names = [n for n in pub.git("ls-tree", "--name-only", base, cwd=WORK).stdout.decode().split("\n") if FILE_RE.match(n)]
        names = sorted(names)[:MAX_FILES]  # 이름이 누른 시각이라 누른 차례대로
        for n in names:
            size = int(pub.git("cat-file", "-s", "%s:%s" % (base, n), cwd=WORK).stdout)
            blob = pub.git("cat-file", "blob", "%s:%s" % (base, n), cwd=WORK).stdout if size <= MAX_BYTES else b""
            changed |= apply(FILE_RE.match(n).group(1), blob, key, done)
        if not names:
            state["inbox"] = base
            break
        pub.git("read-tree", base, cwd=WORK)
        pub.git("rm", "-q", "--cached", "--", *names, cwd=WORK)
        tree = pub.git("write-tree", cwd=WORK).stdout.decode().strip()
        owner = pub.repo_name("inbox").split("/")[0]
        new = pub.git("-c", "user.name=" + owner, "-c", "user.email=%s@users.noreply.github.com" % owner,
                      "commit-tree", tree, "-p", base, "-m", "반영함", cwd=WORK).stdout.decode().strip()
        if pub.git("push", "-q", inbox_url(), new + ":refs/heads/main", cwd=WORK, check=False).returncode == 0:
            if len(names) < MAX_FILES:
                state["inbox"] = new
                break
    return changed


def phone_config():
    """폰에 (암호화해서) 보내는 보내기 설정과 최근 결과. 토큰이 없으면 None = 폰에서 버튼이 안 보인다."""
    try:
        with open(TOKEN, encoding="ascii") as f:
            token = f.read().strip()
    except OSError:
        return None
    if not token:
        return None
    return {"api": api_base(), "repo": pub.repo_name("inbox"), "token": token, "done": dict(load(DONE, [])[-300:])}


def api_base():
    return "https://api.github.com"
