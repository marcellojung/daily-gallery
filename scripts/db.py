#!/usr/bin/env python3
"""데일리 갤러리 데이터베이스 (data/gallery.db, SQLite).

요약(.md)·인포그래픽(.html) 파일을 읽어 날마다 누적되는 표로 보관한다.
- 파일이 나중에 지워지거나 옮겨져도 DB의 행은 남는다(누적).
- '봤어요' 표시(watched)는 DB에만 저장되고, build를 다시 돌려도 지워지지 않는다.

명령:
  python3 scripts/db.py watch <영상ID> on|off   봤어요 표시/해제 (앱의 버튼이 이걸 부른다)
  python3 scripts/db.py export                  data/watched.js 다시 만들기
  python3 scripts/db.py stats                   날짜별 누적 현황 출력
  python3 scripts/db.py csv [파일]               영상 표를 CSV로 내보내기 (기본: data/videos.csv)

다른 도구로 열어보기: DB Browser for SQLite 등으로 data/gallery.db를 열면 된다.
표: videos(영상), video_tags(종목·키워드), video_ideas(투자 아이디어), infographics(시황),
    daily_summary(날짜별 영상 수·본 수 뷰)
"""
import csv
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, VIDEO_ID_RE, ensure_dirs, now_kst  # noqa: E402

DB_PATH = os.path.join(DATA_DIR, "gallery.db")
WATCHED_JS = os.path.join(DATA_DIR, "watched.js")
SCHEMA_VERSION = "1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS videos (
  id            TEXT PRIMARY KEY,
  date          TEXT,             -- 업로드 날짜(한국시간, YYYY-MM-DD)
  channel       TEXT,
  title         TEXT,
  url           TEXT,
  published     TEXT,
  status        TEXT,             -- done | pending
  source        TEXT,             -- transcript | description
  summarizer    TEXT,
  summarized_at TEXT,
  one_liner     TEXT,
  summary_md    TEXT,             -- 요약 본문(마크다운)
  tags          TEXT,             -- JSON 배열
  ideas         TEXT,             -- JSON 배열
  file          TEXT,             -- youtube/summaries/... 경로
  first_seen_at TEXT,             -- DB에 처음 들어온 시각
  updated_at    TEXT,
  watched       INTEGER NOT NULL DEFAULT 0,
  watched_at    TEXT
);
CREATE INDEX IF NOT EXISTS videos_date ON videos(date);
CREATE INDEX IF NOT EXISTS videos_channel ON videos(channel);
CREATE TABLE IF NOT EXISTS video_tags (video_id TEXT, tag TEXT, PRIMARY KEY (video_id, tag));
CREATE TABLE IF NOT EXISTS video_ideas (video_id TEXT, idx INTEGER, text TEXT, PRIMARY KEY (video_id, idx));
CREATE TABLE IF NOT EXISTS infographics (
  date          TEXT PRIMARY KEY,
  headline      TEXT,
  file          TEXT,
  first_seen_at TEXT,
  updated_at    TEXT
);
CREATE VIEW IF NOT EXISTS daily_summary AS
  SELECT date,
         COUNT(*) AS videos,
         SUM(status = 'done') AS summarized,
         SUM(watched) AS watched,
         GROUP_CONCAT(DISTINCT channel) AS channels
  FROM videos GROUP BY date ORDER BY date DESC;
"""


def connect():
    ensure_dirs()
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    # 저널 파일을 지우지 않고 비우기만 한다(삭제 권한이 없는 환경에서도 동작).
    con.execute("PRAGMA journal_mode=TRUNCATE")
    con.executescript(SCHEMA)
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    return con


def _now():
    return now_kst().isoformat(timespec="seconds")


def upsert_video(con, v):
    """요약 파일 또는 대기열에서 읽은 영상 1개를 넣거나 갱신한다. watched·first_seen_at은 건드리지 않는다."""
    now = _now()
    row = con.execute("SELECT status FROM videos WHERE id = ?", (v["id"],)).fetchone()
    if row and row["status"] == "done" and v["status"] == "pending":
        return  # 이미 요약된 영상을 대기 상태로 되돌리지 않는다
    fields = ("date", "channel", "title", "url", "published", "status", "source", "summarizer",
              "summarized_at", "one_liner", "summary_md", "file")
    values = [v.get(k, "") or "" for k in fields]
    tags = json.dumps(v.get("tags", []), ensure_ascii=False)
    ideas = json.dumps(v.get("ideas", []), ensure_ascii=False)
    if row:
        con.execute("UPDATE videos SET %s, tags = ?, ideas = ?, updated_at = ? WHERE id = ?"
                    % ", ".join("%s = ?" % k for k in fields), values + [tags, ideas, now, v["id"]])
    else:
        con.execute("INSERT INTO videos (id, %s, tags, ideas, first_seen_at, updated_at) VALUES (?, %s, ?, ?, ?, ?)"
                    % (", ".join(fields), ", ".join("?" * len(fields))), [v["id"]] + values + [tags, ideas, now, now])
    con.execute("DELETE FROM video_tags WHERE video_id = ?", (v["id"],))
    con.executemany("INSERT OR IGNORE INTO video_tags VALUES (?, ?)", [(v["id"], t) for t in v.get("tags", [])])
    con.execute("DELETE FROM video_ideas WHERE video_id = ?", (v["id"],))
    con.executemany("INSERT INTO video_ideas VALUES (?, ?, ?)", [(v["id"], i, t) for i, t in enumerate(v.get("ideas", []))])


def upsert_infographic(con, item):
    now = _now()
    con.execute("""INSERT INTO infographics (date, headline, file, first_seen_at, updated_at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(date) DO UPDATE SET headline = excluded.headline, file = excluded.file,
                   updated_at = excluded.updated_at""",
                (item["date"], item.get("headline", ""), item.get("file", ""), now, now))


def all_videos(con):
    out = []
    for r in con.execute("SELECT * FROM videos ORDER BY date DESC, published DESC"):
        d = dict(r)
        d["tags"] = json.loads(d["tags"] or "[]")
        d["ideas"] = json.loads(d["ideas"] or "[]")
        d["watched"] = bool(d["watched"])
        out.append(d)
    return out


def all_infographics(con):
    return [dict(r) for r in con.execute("SELECT date, headline, file FROM infographics ORDER BY date DESC")]


def daily(con, limit=60):
    return [dict(r) for r in con.execute("SELECT * FROM daily_summary LIMIT ?", (limit,))]


def export_watched(con):
    """앱이 다시 빌드하지 않고도 '봤어요' 상태를 읽을 수 있게 data/watched.js를 쓴다."""
    m = {r["id"]: r["watched_at"] or "" for r in con.execute("SELECT id, watched_at FROM videos WHERE watched = 1")}
    payload = json.dumps(m, ensure_ascii=False).replace("</", "<\\/")
    tmp = WATCHED_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.WATCHED = %s;\n" % payload)
    os.replace(tmp, WATCHED_JS)


def set_watched(con, vid, on):
    cur = con.execute("UPDATE videos SET watched = ?, watched_at = ? WHERE id = ?",
                      (1 if on else 0, _now() if on else None, vid))
    return cur.rowcount


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    con = connect()
    try:
        if cmd == "watch":
            if len(argv) < 3 or not VIDEO_ID_RE.match(argv[1]) or argv[2] not in ("on", "off", "1", "0"):
                print("사용법: db.py watch <영상ID> on|off", file=sys.stderr)
                return 2
            with con:
                n = set_watched(con, argv[1], argv[2] in ("on", "1"))
            export_watched(con)
            if not n:
                print("DB에 없는 영상이에요: " + argv[1], file=sys.stderr)
                return 1
            print("ok")
        elif cmd == "export":
            export_watched(con)
            print("watched.js 갱신")
        elif cmd == "stats":
            for d in daily(con, 1000):
                print("%s  영상 %3d  요약 %3d  봤음 %3d  %s" % (d["date"], d["videos"], d["summarized"] or 0,
                                                       d["watched"] or 0, d["channels"] or ""))
        elif cmd == "csv":
            path = argv[1] if len(argv) > 1 else os.path.join(DATA_DIR, "videos.csv")
            cols = ["date", "channel", "title", "url", "status", "source", "one_liner", "tags", "ideas", "watched", "watched_at"]
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["날짜", "채널", "제목", "주소", "상태", "요약 출처", "한줄 요약", "종목·키워드", "투자 아이디어", "봤음", "본 시각"])
                for v in all_videos(con):
                    w.writerow([" / ".join(v[c]) if c in ("tags", "ideas") else ("O" if c == "watched" and v[c] else ("" if c == "watched" else v[c]))
                                for c in cols])
            print("CSV 저장: " + path)
        else:
            print("알 수 없는 명령: " + cmd, file=sys.stderr)
            return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
