#!/usr/bin/env python3
"""데일리 갤러리 데이터베이스 (data/gallery.db, SQLite).

요약(.md)·인포그래픽(.html) 파일을 읽어 날마다 누적되는 표로 보관한다.
- 파일이 나중에 지워지거나 옮겨져도 DB의 행은 남는다(누적).
- '봤어요' 표시(watched)는 DB에만 저장되고, build를 다시 돌려도 지워지지 않는다.

명령:
  python3 scripts/db.py watch <영상ID> on|off   봤어요 표시/해제 (앱의 버튼이 이걸 부른다)
  python3 scripts/db.py like <영상ID> on|off    좋아요 표시/해제 (앱의 ♥ 버튼이 이걸 부른다, data/liked.js 다시 쓰기)
  python3 scripts/db.py export                  data/watched.js 다시 만들기
  python3 scripts/db.py stats                   날짜별 누적 현황 출력
  python3 scripts/db.py csv [파일]               영상 표를 CSV로 내보내기 (기본: data/videos.csv)
  python3 scripts/db.py backup                  지금 백업 (data/backups/gallery-날짜.db, 최근 14개. 자동 실행 때 하루 한 번 알아서 함)
  python3 scripts/db.py note < JSON             내 아이디어 추가·수정·삭제 (앱의 '+ 아이디어'가 이걸 부른다)
       {"op":"add","text":"...","source_type":"video|infographic|stock|free","source_id":"...","source_title":"...","quote":"...",
        "images":["data:image/png;base64,..."]}
       {"op":"update","id":3,"text":"...","status":"open|done","images":["남길 파일 이름", "data:..."]}   {"op":"delete","id":3}
  python3 scripts/db.py notes                   내 아이디어 목록 출력 (notes/ideas.md, data/notes.js 다시 쓰기)
  python3 scripts/db.py leave < JSON            플래너 탭 저장 (앱이 부른다): {"id":"settings|goals|wYYYY-MM-DD|t_xxx","data":{...}}
                                                바뀔 때마다 data/leave-data.js(페이지용)를 다시 쓴다

다른 도구로 열어보기: DB Browser for SQLite 등으로 data/gallery.db를 열면 된다.
표: videos(영상), video_tags(종목·키워드), video_ideas(투자 아이디어), infographics(시황),
    daily_summary(날짜별 영상 수·본 수 뷰), notes(내가 직접 적은 투자 아이디어),
    leave_docs(플래너 탭: 기간 설정·목표·주간 체크·할 일, id별 JSON 한 덩어리)

내 아이디어는 DB에 저장되고, 바뀔 때마다 notes/ideas.md(사람이 읽는 백업, git에는 안 들어감)와
data/notes.js(페이지용)를 다시 쓴다. 붙인 이미지는 notes/images/에 파일로 두고 DB에는 이름만 적는다.
"""
import base64
import binascii
import csv
import glob
import json
import re
import os
import secrets
import shutil
import sqlite3
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, ROOT, ensure_dirs, now_kst, settings  # noqa: E402

# 콘텐츠 ID: 유튜브 영상ID(11자) 또는 블로그 글 'nb-<블로그아이디>-<글번호>'
CONTENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")

DB_PATH = os.path.join(DATA_DIR, "gallery.db")
WATCHED_JS = os.path.join(DATA_DIR, "watched.js")
LIKED_JS = os.path.join(DATA_DIR, "liked.js")
NOTES_JS = os.path.join(DATA_DIR, "notes.js")
NOTES_MD = os.path.join(ROOT, "notes", "ideas.md")
NOTE_SOURCES = ("video", "infographic", "stock", "free")
NOTE_MAX = 4000
IMG_DIR = os.path.join(ROOT, "notes", "images")
IMG_NAME_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{8}\.(png|jpg)$")
IMG_KINDS = {"png": ("png", b"\x89PNG\r\n\x1a\n"), "jpeg": ("jpg", b"\xff\xd8\xff")}  # 데이터 주소의 종류 → (확장자, 파일 첫머리)
IMG_COUNT, IMG_BYTES = 6, 8 * 1024 * 1024
LEAVE_JS = os.path.join(DATA_DIR, "leave-data.js")
LEAVE_ID_RE = re.compile(r"^(settings|goals|w\d{4}-\d{2}-\d{2}|t_[A-Za-z0-9_]{1,40})$")
LEAVE_MAX = 20000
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
  watched_at    TEXT,
  kind          TEXT NOT NULL DEFAULT 'youtube'   -- youtube | blog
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
CREATE TABLE IF NOT EXISTS notes (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at    TEXT,
  updated_at    TEXT,
  text          TEXT NOT NULL,     -- 내가 적은 아이디어
  source_type   TEXT,              -- video | infographic | stock | free
  source_id     TEXT,              -- 영상ID, 인포그래픽 날짜, 종목 심볼
  source_title  TEXT,
  source_url    TEXT,
  quote         TEXT,              -- 담아온 원문(요약 속 아이디어 문장 등)
  status        TEXT NOT NULL DEFAULT 'open'   -- open | done
);
CREATE INDEX IF NOT EXISTS notes_source ON notes(source_type, source_id);
CREATE VIEW IF NOT EXISTS daily_summary AS
  SELECT date,
         COUNT(*) AS videos,
         SUM(status = 'done') AS summarized,
         SUM(watched) AS watched,
         GROUP_CONCAT(DISTINCT channel) AS channels
  FROM videos GROUP BY date ORDER BY date DESC;
CREATE TABLE IF NOT EXISTS leave_docs (
  id         TEXT PRIMARY KEY,  -- settings | goals | wYYYY-MM-DD(주) | t_...(할 일)
  data       TEXT NOT NULL,     -- JSON
  updated_at TEXT NOT NULL
);
"""


def connect():
    ensure_dirs()
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    # 저널 파일을 지우지 않고 비우기만 한다(삭제 권한이 없는 환경에서도 동작).
    con.execute("PRAGMA journal_mode=TRUNCATE")
    con.executescript(SCHEMA)
    # 두 프로세스가 동시에 처음 열어도 스키마 변경은 한 번만 한다.
    con.execute("BEGIN IMMEDIATE")
    note_cols = {r[1] for r in con.execute("PRAGMA table_info(notes)")}
    for col in ("remind_on", "notified_on", "images"):  # images: notes/images/ 안의 파일 이름 (JSON 배열, 없으면 빈칸)
        if col not in note_cols:
            con.execute("ALTER TABLE notes ADD COLUMN " + col + " TEXT NOT NULL DEFAULT ''")
    # 예전 DB에 새 열 추가 (kind: 유튜브/블로그 구분)
    cols = {r[1] for r in con.execute("PRAGMA table_info(videos)")}
    if "kind" not in cols:
        con.execute("ALTER TABLE videos ADD COLUMN kind TEXT NOT NULL DEFAULT 'youtube'")
    # 좋아요 (봤어요처럼 DB에만 저장, 다시 빌드해도 유지)
    if "liked" not in cols:
        con.execute("ALTER TABLE videos ADD COLUMN liked INTEGER NOT NULL DEFAULT 0")
    if "liked_at" not in cols:
        con.execute("ALTER TABLE videos ADD COLUMN liked_at TEXT")
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    con.commit()
    return con


BACKUP_KEEP = 14


def backup(force=False):
    """gallery.db를 하루 한 번 복사해 최근 BACKUP_KEEP개를 남긴다. 만든 파일 경로(이미 있거나 DB가 없으면 "").

    기본 위치는 data/backups. settings.json에 "backup_dir"(예: 외장 디스크 폴더)를 적으면 그곳에 만든다.
    열려 있는 DB도 안전하게 복사하도록 sqlite 백업 기능을 쓰고, 복사본이 멀쩡한지 확인한 뒤에만 옛것을 지운다.
    """
    if not os.path.exists(DB_PATH):
        return ""
    folder = os.path.expanduser(str(settings().get("backup_dir") or "").strip()) or os.path.join(DATA_DIR, "backups")
    path = os.path.join(folder, "gallery-%s.db" % now_kst().strftime("%Y-%m-%d"))
    if os.path.exists(path) and not force:
        return ""
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    os.close(os.open(tmp, os.O_CREAT | os.O_WRONLY, 0o600))  # 투자 기록이 들어 있어 나만 읽게
    src = sqlite3.connect(DB_PATH, timeout=15)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if ok != "ok":
        os.remove(tmp)
        raise RuntimeError("DB가 손상된 것 같아요: %s" % " ".join(str(ok).split())[:120])
    os.replace(tmp, path)
    for old in sorted(glob.glob(os.path.join(folder, "gallery-????-??-??.db")))[:-BACKUP_KEEP]:
        os.remove(old)
    if settings().get("backup_dir"):  # 다른 곳에 백업할 때는 아이디어에 붙인 이미지도 함께 (한 번 만든 이미지는 바뀌지 않아 없는 것만)
        for img in glob.glob(os.path.join(IMG_DIR, "*.*")):
            to = os.path.join(folder, "images", os.path.basename(img))
            if not os.path.exists(to):
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.copyfile(img, to + ".tmp")
                os.replace(to + ".tmp", to)
    return path


def _now():
    return now_kst().isoformat(timespec="seconds")


def upsert_video(con, v):
    """요약 파일 또는 대기열에서 읽은 영상 1개를 넣거나 갱신한다. watched·first_seen_at은 건드리지 않는다."""
    now = _now()
    row = con.execute("SELECT status FROM videos WHERE id = ?", (v["id"],)).fetchone()
    if row and row["status"] == "done" and v["status"] == "pending":
        return  # 이미 요약된 영상을 대기 상태로 되돌리지 않는다
    fields = ("date", "channel", "title", "url", "published", "status", "source", "summarizer",
              "summarized_at", "one_liner", "summary_md", "file", "kind")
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
        d["liked"] = bool(d.get("liked"))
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


def export_liked(con):
    """'좋아요' 상태를 data/liked.js로 쓴다 (watched.js와 같은 방식)."""
    m = {r["id"]: r["liked_at"] or "" for r in con.execute("SELECT id, liked_at FROM videos WHERE liked = 1")}
    payload = json.dumps(m, ensure_ascii=False).replace("</", "<\\/")
    tmp = LIKED_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.LIKED = %s;\n" % payload)
    os.replace(tmp, LIKED_JS)


# ---------- 내 아이디어 ----------
def _note(row):
    d = dict(row)
    d["images"] = json.loads(d["images"] or "[]")
    return d


def all_notes(con):
    return [_note(r) for r in con.execute("SELECT * FROM notes ORDER BY created_at DESC, id DESC")]


def _save_images(items, old):
    """화면이 보낸 이미지 목록 → 파일 이름 목록. 이미 붙어 있던 이름은 그대로 두고, 데이터 주소는 파일로 만든다.

    하나라도 이상하면 새로 만든 파일을 모두 지우고 멈춘다."""
    if not isinstance(items, list) or len(items) > IMG_COUNT:
        raise ValueError("이미지는 %d장까지 붙일 수 있어요" % IMG_COUNT)
    names, made = [], []
    try:
        for it in items:
            if it in old:
                names.append(it)
                continue
            m = re.match(r"data:image/(png|jpeg);base64,", it) if isinstance(it, str) else None
            if not m:
                raise ValueError("PNG나 JPG 이미지만 붙일 수 있어요")
            if len(it) > IMG_BYTES * 4 // 3 + 64:
                raise ValueError("이미지가 너무 커요 (한 장에 8MB까지)")
            ext, magic = IMG_KINDS[m[1]]
            try:
                raw = base64.b64decode(it[m.end():], validate=True)
            except binascii.Error:
                raw = b""
            if not raw.startswith(magic):
                raise ValueError("이미지를 읽지 못했어요")
            name = "%s-%s.%s" % (now_kst().strftime("%Y%m%d-%H%M%S"), secrets.token_hex(4), ext)
            os.makedirs(IMG_DIR, exist_ok=True)
            made.append(name)
            with open(os.path.join(IMG_DIR, name), "wb") as f:
                f.write(raw)
            names.append(name)
    except (ValueError, OSError):
        drop_images(made)
        raise
    return names


def drop_images(names):
    for n in names:
        if IMG_NAME_RE.match(n):
            try:
                os.remove(os.path.join(IMG_DIR, n))
            except OSError:
                pass


def _clean(v, n=500):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v or ""))[:n]


def note_op(con, req):
    """돌려주는 값의 _gone은 이제 쓰지 않는 이미지 이름. DB에 저장된 것을 확인한 뒤 부른 쪽이 지운다"""
    op, gone = req.get("op"), []
    now = _now()
    reminder = req.get("remind_on", "")
    if reminder != "":
        try:
            if date.fromisoformat(reminder).isoformat() != reminder:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("다시 볼 날짜를 확인해 주세요") from None
    if op == "add":
        text = _clean(req.get("text"), NOTE_MAX).strip()
        if not text and not req.get("images"):
            raise ValueError("내용이 비어 있어요")
        st = req.get("source_type") if req.get("source_type") in NOTE_SOURCES else "free"
        sid = _clean(req.get("source_id"), 80)
        if st == "video" and not CONTENT_ID_RE.match(sid):
            st, sid = "free", ""
        url = _clean(req.get("source_url"), 300)
        if url and not url.startswith("https://"):
            url = ""
        images = _save_images(req.get("images") or [], [])
        cur = con.execute("""INSERT INTO notes (created_at, updated_at, text, source_type, source_id, source_title, source_url, quote, images)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                          (now, now, text, st, sid, _clean(req.get("source_title"), 300), url, _clean(req.get("quote"), 1000), json.dumps(images) if images else ""))
        nid = cur.lastrowid
    elif op in ("update", "delete"):
        nid = int(req.get("id") or 0)
        row = con.execute("SELECT * FROM notes WHERE id = ?", (nid,)).fetchone()
        if not row:
            raise ValueError("없는 아이디어예요: %s" % nid)
        old = _note(row)["images"]
        if op == "delete":
            con.execute("DELETE FROM notes WHERE id = ?", (nid,))
            return {"ok": True, "deleted": nid, "_gone": old}
        if "text" in req:
            text = _clean(req.get("text"), NOTE_MAX).strip()
            if not text and not req.get("images", old):
                raise ValueError("내용이 비어 있어요")
        if "images" in req:
            images = _save_images(req["images"], old)
            gone = [n for n in old if n not in images]
            con.execute("UPDATE notes SET images = ?, updated_at = ? WHERE id = ?", (json.dumps(images) if images else "", now, nid))
        if "text" in req:
            con.execute("UPDATE notes SET text = ?, updated_at = ? WHERE id = ?", (text, now, nid))
        if req.get("status") in ("open", "done"):
            con.execute("UPDATE notes SET status = ?, updated_at = ? WHERE id = ?", (req["status"], now, nid))
    else:
        raise ValueError("알 수 없는 작업: %s" % op)
    if "remind_on" in req:
        con.execute("""UPDATE notes SET remind_on=?, notified_on='', updated_at=?
                       WHERE id=? AND remind_on<>?""", (reminder, now, nid, reminder))
    return {"ok": True, "note": _note(con.execute("SELECT * FROM notes WHERE id = ?", (nid,)).fetchone()), "_gone": gone}


def notify_reminders(now, notify):
    """예약 실행에서 날짜가 된 미완료 항목을 한 번만 알린다. 본문은 잠금 화면에 노출하지 않는다."""
    if now.hour < 8 or not os.path.isfile(DB_PATH):
        return 0
    con = connect()
    try:
        with con:
            day = now.date().isoformat()
            count = con.execute("""UPDATE notes SET notified_on=remind_on
                WHERE status='open' AND remind_on<>'' AND remind_on<=? AND notified_on<>remind_on""", (day,)).rowcount
            if count and not notify("다시 볼 아이디어가 %d개 있어요. 내 아이디어에서 확인하세요." % count, go="#ideas"):
                con.rollback()
                return 0
            return count
    finally:
        con.close()


def export_notes(con):
    notes = all_notes(con)
    payload = json.dumps(notes, ensure_ascii=False).replace("</", "<\\/")
    tmp = NOTES_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.NOTES = %s;\n" % payload)
    os.replace(tmp, NOTES_JS)
    # 사람이 읽는 백업 (git에는 안 들어감, .gitignore)
    os.makedirs(os.path.dirname(NOTES_MD), exist_ok=True)
    if not notes and os.path.exists(NOTES_MD):
        with open(NOTES_MD, encoding="utf-8") as f:
            if "\n- [" in f.read():
                return  # DB가 비어 있는데 백업에는 아이디어가 있으면 백업을 지우지 않는다(DB를 잃어버린 경우)
    lines = ["# 내 투자 아이디어", "",
             "> 데일리 갤러리 앱에서 추가한 아이디어를 자동으로 옮겨 적은 파일이에요. "
             "여기서 고쳐도 다음 저장 때 덮어써지니, 고칠 때는 앱의 '내 아이디어' 탭에서 고쳐 주세요.", ""]
    day = None
    for n in notes:
        d = (n["created_at"] or "")[:10]
        if d != day:
            lines += ["", "## " + d, ""]
            day = d
        body = (n["text"] or "(이미지)").replace("\r", "").split("\n")
        lines.append("- [%s] %s" % ("x" if n["status"] == "done" else " ", body[0]))
        lines += ["  " + l for l in body[1:]]
        if n.get("remind_on"):
            lines.append("  다시 볼 날 · " + n["remind_on"])
        if n.get("quote"):
            lines.append("  > " + n["quote"].replace("\n", " "))
        lines += ["  ![](images/%s)" % i for i in n["images"]]
        if n["source_type"] == "video":
            src = "%s · %s" % ("블로그" if str(n["source_id"]).startswith("nb-") else "유튜브", n["source_title"] or n["source_id"])
            if n.get("source_url"):
                src = "[%s](%s)" % (src, n["source_url"])
        elif n["source_type"] == "infographic":
            src = "시황 인포그래픽 %s" % n["source_id"]
        elif n["source_type"] == "stock":
            src = "종목 · %s (%s)" % (n["source_title"], n["source_id"])
        else:
            src = n.get("source_title") or ""
            if src and n.get("source_url"):
                src = "[%s](%s)" % (src, n["source_url"])
        lines.append("  <sub>%s%s</sub>" % ((n["created_at"] or "")[11:16], " · " + src if src else ""))
    tmp = NOTES_MD + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    os.replace(tmp, NOTES_MD)


def leave_op(con, req):
    """육아휴직 탭의 문서 하나(id별 JSON)를 넣거나 바꾼다."""
    did = str(req.get("id") or "")
    if not LEAVE_ID_RE.match(did):
        raise ValueError("알 수 없는 항목이에요: %s" % did[:40])
    data = req.get("data")
    if isinstance(req.get("patch"), dict):  # 폰에서 체크한 것: 지금 내용에 바뀐 값만 합친다
        row = con.execute("SELECT data FROM leave_docs WHERE id = ?", (did,)).fetchone()
        if not row:
            raise ValueError("없는 할 일이에요")
        old = json.loads(row["data"])
        data = dict(old, **req["patch"])
        data["_t"] = max(int(now_kst().timestamp() * 1000), int(old.get("_t") or 0) + 1)  # 화면은 _t가 큰 쪽을 쓴다
    if not isinstance(data, dict):
        raise ValueError("내용이 비어 있어요")
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw) > LEAVE_MAX:
        raise ValueError("내용이 너무 길어요")
    con.execute("""INSERT INTO leave_docs (id, data, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at""",
                (did, raw, _now()))
    return {"ok": True, "id": did}


def export_leave(con):
    docs = {}
    for r in con.execute("SELECT id, data FROM leave_docs ORDER BY id"):
        try:
            docs[r["id"]] = json.loads(r["data"])
        except ValueError:
            pass
    payload = json.dumps(docs, ensure_ascii=False).replace("</", "<\\/")
    tmp = LEAVE_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.LEAVE = %s;\n" % payload)
    os.replace(tmp, LEAVE_JS)


def set_liked(con, vid, on):
    cur = con.execute("UPDATE videos SET liked = ?, liked_at = ? WHERE id = ?",
                      (1 if on else 0, _now() if on else None, vid))
    return cur.rowcount


def set_watched(con, vid, on):
    cur = con.execute("UPDATE videos SET watched = ?, watched_at = ? WHERE id = ?",
                      (1 if on else 0, _now() if on else None, vid))
    return cur.rowcount


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "backup":
        print("백업: " + (backup(force=True) or "DB가 아직 없어요"))
        return 0
    con = connect()
    try:
        if cmd == "watch":
            if len(argv) < 3 or not CONTENT_ID_RE.match(argv[1]) or argv[2] not in ("on", "off", "1", "0"):
                print("사용법: db.py watch <영상ID> on|off", file=sys.stderr)
                return 2
            with con:
                n = set_watched(con, argv[1], argv[2] in ("on", "1"))
            export_watched(con)
            if not n:
                print("DB에 없는 영상이에요: " + argv[1], file=sys.stderr)
                return 1
            print("ok")
        elif cmd == "like":
            if len(argv) < 3 or not CONTENT_ID_RE.match(argv[1]) or argv[2] not in ("on", "off", "1", "0"):
                print("사용법: db.py like <영상ID> on|off", file=sys.stderr)
                return 2
            with con:
                n = set_liked(con, argv[1], argv[2] in ("on", "1"))
            export_liked(con)
            if not n:
                print("DB에 없는 영상이에요: " + argv[1], file=sys.stderr)
                return 1
            print("ok")
        elif cmd == "note":
            try:
                req = json.loads(sys.stdin.read() or "{}")
                with con:
                    res = note_op(con, req)
            except (ValueError, TypeError, sqlite3.Error) as exc:
                print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
                return 1
            except OSError as exc:
                print(json.dumps({"ok": False, "error": "이미지를 저장하지 못했어요: %s" % exc.strerror}, ensure_ascii=False))
                return 1
            drop_images(res.pop("_gone", []))
            export_notes(con)
            print(json.dumps(res, ensure_ascii=False))
        elif cmd == "leave":
            try:
                req = json.loads(sys.stdin.read() or "{}")
                with con:
                    res = leave_op(con, req)
            except (ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
                print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
                return 1
            export_leave(con)
            print(json.dumps(res, ensure_ascii=False))
        elif cmd == "notes":
            export_notes(con)
            for n in all_notes(con):
                print("%s  %s  %s" % (n["created_at"][:16], "완료" if n["status"] == "done" else "    ", (n["text"] or "(이미지)").split("\n")[0][:80]))
        elif cmd == "export":
            export_watched(con)
            export_notes(con)
            export_leave(con)
            export_liked(con)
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
