#!/usr/bin/env python3
"""갤러리 데이터 생성: infographics/, youtube/summaries/, youtube/queue/를 읽어 data/gallery-data.js를 만든다.

index.html은 file://로 열어도 동작하도록 JSON 대신 <script src="data/gallery-data.js">로 데이터를 읽는다.
읽은 내용은 data/gallery.db(SQLite)에 날마다 누적하고, 페이지 데이터는 DB에서 만든다(scripts/db.py 참고).
"""
import glob
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (DATA_DIR, INFOGRAPHIC_DIR, QUEUE_DIR, ROOT, SUMMARY_DIR, ensure_dirs,  # noqa: E402
                    load_json, now_kst)
import db  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
IDEA_HEADINGS = ("투자 아이디어", "투자아이디어", "아이디어", "체크포인트")


# ---------- 아주 작은 마크다운 변환기 (요약 파일용) ----------
def inline(text):
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", r'<code>\1</code>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: '<a href="%s" target="_blank" rel="noopener">%s</a>' % (m.group(2).replace('"', "%22"), m.group(1)), t)
    return t


def md_to_html(md):
    out, in_list, in_table = [], False, False
    for raw in md.splitlines():
        line = raw.rstrip()
        # 표: | a | b |
        if line.strip().startswith("|") and line.strip().endswith("|"):
            cells = [c.strip() for c in line.strip()[1:-1].split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                continue
            if in_list:
                out.append("</ul>")
                in_list = False
            if not in_table:
                out.append('<div class="mdtable"><table>')
                in_table = True
                out.append("<tr>%s</tr>" % "".join("<th>%s</th>" % inline(c) for c in cells))
            else:
                out.append("<tr>%s</tr>" % "".join("<td>%s</td>" % inline(c) for c in cells))
            continue
        if in_table:
            out.append("</table></div>")
            in_table = False
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>%s</li>" % inline(bullet.group(1)))
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if not line.strip():
            continue
        q = re.match(r"^>\s?(.*)$", line)
        if q:
            out.append("<blockquote>%s</blockquote>" % inline(q.group(1)))
            continue
        h = re.match(r"^(#{1,4})\s+(.*)$", line)
        if h:
            level = min(len(h.group(1)) + 2, 6)
            out.append("<h%d>%s</h%d>" % (level, inline(h.group(2)), level))
        else:
            out.append("<p>%s</p>" % inline(line))
    if in_list:
        out.append("</ul>")
    if in_table:
        out.append("</table></div>")
    return "\n".join(out)


def split_frontmatter(text):
    meta, body = {}, text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    v = v.strip()
                    if len(v) >= 2 and v[0] == v[-1] == '"':
                        v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
                    elif len(v) >= 2 and v[0] == v[-1] == "'":
                        v = v[1:-1]
                    meta[k.strip()] = v
            body = text[end + 4:].lstrip("\n")
    return meta, body


def sections(body):
    """## 제목 기준으로 본문을 나눈다."""
    result, current, buf = [], None, []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.*)$", line)
        if m:
            if current is not None or buf:
                result.append((current, "\n".join(buf).strip()))
            current, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if current is not None or buf:
        result.append((current, "\n".join(buf).strip()))
    return result


def bullets(md):
    return [re.sub(r"\*\*|`", "", re.sub(r"^\s*[-*]\s+", "", l)).strip()
            for l in md.splitlines() if re.match(r"^\s*[-*]\s+", l)]


# ---------- 수집 ----------
def collect_infographics():
    items = []
    for path in glob.glob(os.path.join(INFOGRAPHIC_DIR, "*.html")):
        date = os.path.basename(path)[:-5]
        if not DATE_RE.match(date):
            continue
        with open(path, encoding="utf-8", errors="ignore") as f:
            doc = f.read()
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", doc, re.S | re.I)
        title = re.sub(r"<[^>]+>", "", h1.group(1)).strip() if h1 else ""
        title = html.unescape(re.sub(r"\s+", " ", title))
        items.append({"date": date, "file": "infographics/%s.html" % date, "headline": title[:140]})
    items.sort(key=lambda x: x["date"], reverse=True)
    return items


def collect_videos():
    videos = []
    for path in glob.glob(os.path.join(SUMMARY_DIR, "*", "*.md")):
        day = os.path.basename(os.path.dirname(path))
        with open(path, encoding="utf-8", errors="ignore") as f:
            meta, body = split_frontmatter(f.read())
        vid = meta.get("id") or os.path.basename(path)[:-3]
        parts = sections(body)
        one_liner, ideas, tags = "", [], []
        for title, md in parts:
            if title and "한줄" in title.replace(" ", ""):
                one_liner = re.sub(r"\s+", " ", re.sub(r"\*\*|`|^\s*[-*]\s+", "", md, flags=re.M)).strip()
            if title and any(k in title for k in IDEA_HEADINGS):
                ideas.extend(bullets(md))
            if title and ("종목" in title or "키워드" in title):
                tags.extend(re.findall(r"`([^`]+)`", md) or [t.strip() for t in re.split(r"[,·]", md) if t.strip()])
        if meta.get("tags"):
            tags.extend(t.strip() for t in meta["tags"].split(",") if t.strip())
        seen, uniq = set(), []
        for t in tags:
            if t not in seen and len(t) <= 30:
                seen.add(t)
                uniq.append(t)
        videos.append({
            "id": vid, "date": day if DATE_RE.match(day) else meta.get("published", "")[:10],
            "channel": meta.get("channel", ""), "title": meta.get("title", vid),
            "url": meta.get("url") or "https://www.youtube.com/watch?v=" + vid,
            "published": meta.get("published", ""), "source": meta.get("source", ""),
            "one_liner": one_liner, "ideas": ideas, "tags": uniq[:12],
            "summary_md": body, "status": "done",
            "summarizer": meta.get("summarizer", ""), "summarized_at": meta.get("summarized_at", ""),
            "file": os.path.relpath(path, ROOT).replace(os.sep, "/"),
            "kind": meta.get("kind") or ("blog" if vid.startswith("nb-") else "youtube"),
        })
    done = {v["id"] for v in videos}
    for path in glob.glob(os.path.join(QUEUE_DIR, "*.json")):
        q = load_json(path, {})
        if not q.get("id") or q["id"] in done:
            continue
        videos.append({
            "id": q["id"], "date": (q.get("published") or "")[:10], "channel": q.get("channel", ""),
            "title": q.get("title", ""), "url": q.get("url", ""), "published": q.get("published", ""),
            "source": "", "one_liner": "", "ideas": [], "tags": [], "summary_md": "", "status": "pending",
            "kind": q.get("kind") or ("blog" if q["id"].startswith("nb-") else "youtube"),
        })
    videos.sort(key=lambda v: (v["date"], v["published"]), reverse=True)
    return videos


def collect_archives():
    """blogs.md에 '보관'이 적힌 블로그의 진행 상황과 인사이트 노트."""
    try:
        import blog_archive
        blogs = blog_archive.archive_blogs()
    except Exception:  # blogs.md가 없거나 형식 문제
        return []
    out = []
    for b in blogs:
        pr = blog_archive.progress(b)
        note = blog_archive.paths(b["blog_id"])["note"]
        if os.path.exists(note):
            with open(note, encoding="utf-8") as f:
                text = f.read()
            pr["note_html"] = md_to_html(re.sub(r"^# .*\n", "", text, count=1))
        out.append(pr)
    return out


def main():
    ensure_dirs()
    con = db.connect()
    try:
        # 1) 파일 → DB 누적 (기존 행의 '봤어요' 표시는 유지)
        with con:
            for item in collect_infographics():
                db.upsert_infographic(con, item)
            for v in collect_videos():
                db.upsert_video(con, v)
        # 2) DB → 페이지 데이터
        videos = db.all_videos(con)
        for v in videos:
            v["html"] = md_to_html(v.pop("summary_md") or "")
        data = {
            "built_at": now_kst().isoformat(),
            "infographics": db.all_infographics(con),
            "videos": videos,
            "daily": db.daily(con),
            "archives": collect_archives(),
            "fetch_status": load_json(os.path.join(DATA_DIR, "fetch_status.json"), None),
            "last_update": load_json(os.path.join(DATA_DIR, "last_update.json"), None),
        }
        db.export_watched(con)
        db.export_liked(con)
        db.export_notes(con)
    finally:
        con.close()
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = os.path.join(DATA_DIR, "gallery-data.js")
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.GALLERY = %s;\n" % payload)
    os.replace(tmp, out)
    print("갤러리 갱신: 인포그래픽 %d개, 영상 %d개 (요약 대기 %d개, 봤음 %d개) · DB data/gallery.db" % (
        len(data["infographics"]), len(videos),
        sum(1 for v in videos if v["status"] == "pending"), sum(1 for v in videos if v["watched"])))


if __name__ == "__main__":
    main()
