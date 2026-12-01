#!/usr/bin/env python3
"""맥에서 실행: blogs.md의 네이버 블로그 RSS를 확인해 새 글을 youtube/queue/<id>.json으로 쌓는다.

블로그 글도 유튜브 영상과 같은 대기열·요약 폴더·DB를 쓴다(id가 'nb-'로 시작하고 kind가 blog).
  python3 scripts/fetch_blogs.py                 # 새 글 확인
  python3 scripts/fetch_blogs.py --only-failed   # 지난번 실패한 블로그만 다시
"""
import argparse
import html
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, KST, QUEUE_DIR, ROOT, ensure_dirs, load_json, now_kst, save_json, summary_exists  # noqa: E402
from fetch_youtube import STATUS_PATH, curl, log  # noqa: E402

BLOGS_MD = os.path.join(ROOT, "blogs.md")
SEEN_PATH = os.path.join(DATA_DIR, "blog_seen.json")
STATE_PATH = os.path.join(DATA_DIR, "blog_state.json")
LOOKBACK_HOURS = 24
BACKFILL_HOURS = 72        # 처음 추가한 블로그는 최근 3일치
CATCHUP_MAX_HOURS = 24 * 7
MAX_BODY = 30000
NAVER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")


def parse_blogs(text):
    """blogs.md의 `- 표시이름 | https://blog.naver.com/아이디` 줄을 읽는다."""
    blogs = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("- "):
            continue
        parts = [p.strip().strip("`") for p in line[2:].split("|")]
        if len(parts) < 2 or not parts[0]:
            continue
        m = (re.search(r"[?&]blogId=([A-Za-z0-9_-]+)", parts[1])
             or re.search(r"blog\.naver\.com/(?!PostList|PostView)([A-Za-z0-9_-]+)", parts[1])
             or re.match(r"^([A-Za-z0-9_-]+)$", parts[1]))
        if not m or not NAVER_ID_RE.match(m.group(1)):
            continue
        bid = m.group(1)
        # 세 번째 칸 '보관 2023-12-01' 또는 '보관 3년': 그 날짜 이후 지난 글 전체를 보관하고 인사이트 노트를 만든다
        archive_since = ""
        extra = parts[2] if len(parts) > 2 else ""
        am = re.search(r"보관\s*(\d{4}-\d{2}-\d{2})", extra)
        ym = re.search(r"보관\s*(\d+)\s*년", extra)
        if am:
            archive_since = am.group(1)
        elif ym:
            archive_since = (now_kst() - timedelta(days=365 * int(ym.group(1)))).strftime("%Y-%m-%d")
        blogs.append({"name": parts[0], "blog_id": bid, "url": "https://blog.naver.com/" + bid,
                      "rss": "https://rss.blog.naver.com/%s.xml" % bid, "archive_since": archive_since})
    return blogs


def read_rss(blog):
    xml_text = curl(blog["rss"])
    root = ET.fromstring(xml_text.encode("utf-8"))
    ch = root.find("channel")
    if ch is None:
        raise RuntimeError("RSS 형식이 아니에요 (블로그 주소를 확인해 주세요)")
    title = (ch.findtext("title") or "").strip()
    items = []
    for it in ch.findall("item"):
        link = (it.findtext("link") or "").strip()
        m = re.search(r"/(\d{6,})", link)
        if not m:
            continue
        log_no = m.group(1)
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
        except (TypeError, ValueError):
            pub = None
        desc = re.sub(r"<[^>]+>", " ", html.unescape(it.findtext("description") or ""))
        items.append({"log_no": log_no, "title": (it.findtext("title") or "").strip(),
                      "url": "https://blog.naver.com/%s/%s" % (blog["blog_id"], log_no),
                      "published": pub, "description": re.sub(r"\s+", " ", desc).strip(),
                      "category": (it.findtext("category") or "").strip()})
    return title, items


class _PostText(HTMLParser):
    """네이버 블로그 본문(se-main-container 또는 예전 에디터 영역)의 글자만 뽑는다."""
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0        # 본문 div 안에서의 div 깊이
        self.skip = 0
        self.out = []

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if self.depth == 0:
            if tag == "div" and ("se-main-container" in cls or "se_component_wrap" in cls or cls.strip() == "post-view"
                                 or "postViewArea" in (dict(attrs).get("id") or "")):
                self.depth = 1
            return
        if tag in ("script", "style"):
            self.skip += 1
        if tag == "div":
            self.depth += 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if self.depth == 0:
            return
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag == "div":
            self.depth -= 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.depth and not self.skip:
            self.out.append(data)

    def text(self):
        t = "".join(self.out).replace("​", "")
        t = re.sub(r"[ \t\xa0]+", " ", t)
        t = re.sub(r"\n\s*\n+", "\n\n", t)
        return t.strip()


def fetch_body(blog, log_no):
    url = "https://blog.naver.com/PostView.naver?blogId=%s&logNo=%s&redirect=Dlog&widgetTypeCall=true&directAccess=false" % (
        blog["blog_id"], log_no)
    page = curl(url, timeout=30)
    p = _PostText()
    p.feed(page)
    text = p.text()
    if len(text) < 80:  # 모바일 페이지로 한 번 더
        page = curl("https://m.blog.naver.com/%s/%s" % (blog["blog_id"], log_no), timeout=30)
        p = _PostText()
        p.feed(page)
        text = p.text()
    return text[:MAX_BODY]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-failed", action="store_true")
    args = ap.parse_args(argv)
    ensure_dirs()
    if not os.path.exists(BLOGS_MD):
        return {"channels": [], "queued": []}
    with open(BLOGS_MD, encoding="utf-8") as f:
        blogs = parse_blogs(f.read())
    seen = set(load_json(SEEN_PATH, []))
    state = load_json(STATE_PATH, {})
    if args.only_failed:
        blogs = [b for b in blogs if (state.get(b["blog_id"]) or {}).get("last_error")]
    result = {"channels": [], "queued": []}
    if not blogs:
        return result
    now = now_kst()
    log("%s: %d개" % ("실패한 블로그 다시 확인" if args.only_failed else "블로그 확인", len(blogs)))
    for b in blogs:
        cs = {"name": b["name"], "ok": False, "new": 0, "kind": "blog", "blog_id": b["blog_id"]}
        st = state.get(b["blog_id"]) or {}
        try:
            title, items = read_rss(b)
            cs["blog_title"] = title
            first = not st.get("last_ok_at")
            cutoff = now - timedelta(hours=BACKFILL_HOURS if first else LOOKBACK_HOURS)
            try:
                last_ok = parse_iso(st.get("last_ok_at"))
                if last_ok:
                    cutoff = min(cutoff, max(last_ok - timedelta(hours=1), now - timedelta(hours=CATCHUP_MAX_HOURS)))
            except ValueError:
                pass
            for it in items:
                pid = "nb-%s-%s" % (b["blog_id"], it["log_no"])
                if pid in seen or summary_exists(pid) or os.path.exists(os.path.join(QUEUE_DIR, pid + ".json")):
                    continue
                if it["published"] is None or it["published"] < cutoff:
                    seen.add(pid)
                    continue
                try:
                    body = fetch_body(b, it["log_no"])
                except Exception as exc:  # 본문을 못 받으면 RSS 설명으로 대신
                    log("본문 가져오기 실패 %s: %s" % (pid, exc))
                    body = ""
                save_json(os.path.join(QUEUE_DIR, pid + ".json"), {
                    "id": pid, "kind": "blog", "channel": b["name"], "blog_id": b["blog_id"],
                    "title": it["title"], "url": it["url"], "published": it["published"].isoformat(),
                    "category": it["category"], "description": it["description"][:3000],
                    "body": body, "transcript": body,  # transcript: 예전 요약 경로(예약 작업)와 호환
                    "queued_at": now_kst().isoformat(),
                })
                seen.add(pid)
                cs["new"] += 1
                result["queued"].append({"id": pid, "channel": b["name"], "title": it["title"], "transcript": bool(body)})
                log("새 글: [%s] %s (%s)" % (b["name"], it["title"], "본문 %d자" % len(body) if body else "요약문만"))
            cs["ok"] = True
            state[b["blog_id"]] = {"last_ok_at": now_kst().isoformat(timespec="seconds"), "last_error": "", "fails": 0,
                                   "title": title}
        except Exception as exc:
            cs["error"] = str(exc)[:300]
            state[b["blog_id"]] = dict(st, last_error=cs["error"], last_error_at=now_kst().isoformat(timespec="seconds"),
                                       fails=int(st.get("fails", 0)) + 1)
            cs["fails"] = state[b["blog_id"]]["fails"]
            log("블로그 실패 [%s]: %s" % (b["name"], exc))
        result["channels"].append(cs)
    save_json(SEEN_PATH, sorted(seen))
    save_json(STATE_PATH, state)
    merge_status(result, args.only_failed)
    return result


def parse_iso(s):
    from datetime import datetime
    return datetime.fromisoformat(s).astimezone(KST) if s else None


def merge_status(result, only_failed):
    """fetch_status.json(유튜브 수집 결과)에 블로그 결과를 합쳐 페이지의 실패 표시·다시 수집에 쓰이게 한다."""
    status = load_json(STATUS_PATH, {}) or {}
    chans = status.get("channels", [])
    redone = {c["name"]: c for c in result["channels"]}
    if only_failed:
        chans = [redone.pop(c.get("name"), c) if c.get("kind") == "blog" else c for c in chans]
    else:
        chans = [c for c in chans if c.get("kind") != "blog"]
    chans += list(redone.values())
    status["channels"] = chans
    status["queued"] = (status.get("queued") or []) + result["queued"]
    save_json(STATUS_PATH, status)


if __name__ == "__main__":
    print(main())
