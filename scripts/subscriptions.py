"""관리 화면의 구독 편집. 수집기가 읽는 Markdown에서 바꾼 줄만 교체한다."""
import fcntl
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, quote, unquote, urlsplit
import xml.etree.ElementTree as ET

import common
import fetch_blogs as blogs
import fetch_youtube as yt

FILES = {"youtube": Path(common.CHANNELS_MD), "blog": Path(blogs.BLOGS_MD)}


def address(value):
    raw = str(value or "").strip()
    if raw.startswith("@"):
        raw = "https://www.youtube.com/" + raw
    elif common.CHANNEL_ID_RE.fullmatch(raw):
        raw = "https://www.youtube.com/channel/" + raw
    if "://" not in raw:
        raw = "https://" + raw
    u = urlsplit(raw)
    host = u.netloc.lower()
    path = unquote(u.path).strip("/")
    if u.scheme in ("https", "http") and host in ("blog.naver.com", "m.blog.naver.com"):
        bid = parse_qs(u.query).get("blogId", [path.split("/")[0]])[0]
        if blogs.NAVER_ID_RE.fullmatch(bid) and bid not in ("PostView", "PostList"):
            return "blog", "https://blog.naver.com/" + bid, bid.lower()
    if u.scheme in ("https", "http") and host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        parts = path.split("/")
        if re.fullmatch(r"@[\w.·-]{1,100}", parts[0]):
            return "youtube", "https://www.youtube.com/" + parts[0], ""
        if len(parts) >= 2 and parts[0] == "channel" and common.CHANNEL_ID_RE.fullmatch(parts[1]):
            return "youtube", "https://www.youtube.com/channel/" + parts[1], parts[1]
    raise ValueError("유튜브 @핸들·채널 주소 또는 네이버 블로그 주소를 넣어 주세요.")


def preview(value):
    kind, url, key = address(value)
    if kind == "blog":
        name, items = blogs.read_rss(blogs.parse_blogs("- 미리보기 | " + url)[0])
    else:
        key = key or yt.resolve_channel_id(quote(url, safe=":/@"))
        if not common.CHANNEL_ID_RE.fullmatch(key):
            raise ValueError("채널을 찾지 못했어요. 채널 홈 주소를 확인해 주세요.")
        xml = yt.read_feed(key)
        name = ET.fromstring(xml).findtext("a:title", "", yt.NS)
        items = yt.parse_feed(xml)
    if not items:
        raise ValueError("공개된 최근 글이나 영상이 없어요. 주소를 다시 확인해 주세요.")
    return dict(kind=kind, url=url, key=key, name=re.sub(r"[|`\s]+", " ", name).strip()[:60],
                latest=items[0]["title"][:200])


def rows(kind, lines):
    cache = common.load_json(yt.CACHE_PATH, {}) or {}
    for i, raw in enumerate(lines):
        line = raw.strip()
        paused = line.startswith("#")
        entry = line[1:].strip() if paused else line
        if not entry.startswith(("- ", "* ")) or "|" not in entry:
            continue
        records = (common.parse_channels if kind == "youtube" else blogs.parse_blogs)(entry)
        if not records:
            continue
        r = records[0]
        key = r["blog_id"].lower() if kind == "blog" else r["channel_id"] or cache.get(r["url"], "")
        yield dict(kind=kind, name=r["name"], url=r["url"], key=key, paused=paused, line=i,
                   archive=r.get("archive_since", ""))


def read(path):
    return path.read_bytes() if path.exists() else b""


def change(path, original, lines):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write("".join(lines).encode("utf-8"))
            f.flush()
            if read(path) != original:
                raise ValueError("목록이 바뀌었어요. 새로고침해 주세요.")
            if path.exists():
                temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def handle(req):
    action = req.get("action", "list")
    if action == "preview":
        return {"ok": True, "preview": preview(req.get("url"))}
    Path(common.DATA_DIR).mkdir(exist_ok=True)
    with open(os.path.join(common.DATA_DIR, "subscriptions.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        originals = {k: read(p) for k, p in FILES.items()}
        docs = {k: v.decode("utf-8").splitlines(True) for k, v in originals.items()}
        all_rows = [r for k in docs for r in rows(k, docs[k])]
        if action == "list":
            return {"ok": True, "items": all_rows}
        if action == "add":
            kind, url, key = address(req.get("url"))
            if kind == "youtube":
                key = key or str(req.get("key", ""))
                if not common.CHANNEL_ID_RE.fullmatch(key):
                    raise ValueError("채널 미리보기를 다시 확인해 주세요.")
            name = str(req.get("name") or "").strip()
            if not name or len(name) > 60 or re.search(r"[|`\x00-\x1f\x7f]", name) or len(name.splitlines()) != 1:
                raise ValueError("표시 이름을 60자 안으로 적어 주세요. 줄바꿈·세로줄·백틱은 쓸 수 없어요.")
            for r in all_rows:
                if r["kind"] != kind:
                    continue
                same_url = unquote(r["url"]).rstrip("/").casefold() == url.casefold()
                if r["key"] == key or (same_url and "/channel/" not in url):
                    raise ValueError("이미 목록에 있어요. 일시정지한 구독도 확인해 주세요.")
                if r["name"].casefold() == name.casefold():
                    raise ValueError("같은 표시 이름이 있어요. 다른 이름을 정해 주세요.")
            lines = docs[kind]
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append("- " + name + " | " + url + (" | " + key if kind == "youtube" else "") + "\n")
        elif action in ("pause", "resume", "remove"):
            item = req.get("item")
            if item not in all_rows:
                raise ValueError("목록이 바뀌었어요. 새로고침해 주세요.")
            kind, i = item["kind"], item["line"]
            lines = docs[kind]
            if action == "remove":
                lines.pop(i)
            elif action == "pause" and not item["paused"]:
                lines[i] = "# " + lines[i]
            elif action == "resume" and item["paused"]:
                lines[i] = re.sub(r"^([ \t]*)# ?", r"\1", lines[i])
        else:
            raise ValueError("지원하지 않는 구독 작업이에요.")
        change(FILES[kind], originals[kind], lines)
        return {"ok": True, "items": [r for k in docs for r in rows(k, docs[k])]}
