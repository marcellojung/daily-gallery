"""daily-gallery 공용 경로·도우미 (Python 3.9 호환, 표준 라이브러리만 사용)."""
import json
import os
import re
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KST = timezone(timedelta(hours=9))

CHANNELS_MD = os.path.join(ROOT, "channels.md")
DATA_DIR = os.path.join(ROOT, "data")
INFOGRAPHIC_DIR = os.path.join(ROOT, "infographics")
YT_DIR = os.path.join(ROOT, "youtube")
QUEUE_DIR = os.path.join(YT_DIR, "queue")
SUMMARY_DIR = os.path.join(YT_DIR, "summaries")

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


def now_kst():
    return datetime.now(KST)


def ensure_dirs():
    for d in (DATA_DIR, INFOGRAPHIC_DIR, QUEUE_DIR, SUMMARY_DIR):
        os.makedirs(d, exist_ok=True)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, value):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def parse_channels(text):
    """channels.md에서 `- 이름 | 주소 | 채널ID` 줄을 읽는다. #으로 시작하는 줄은 무시."""
    channels = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("- ") and not line.startswith("* "):
            continue
        parts = [p.strip().strip("`") for p in line[2:].split("|")]
        if len(parts) < 2 or not parts[0]:
            continue
        url = parts[1]
        if not url.startswith("http"):
            if url.startswith("@"):
                url = "https://www.youtube.com/" + url
            elif CHANNEL_ID_RE.match(url):
                url = "https://www.youtube.com/channel/" + url
            else:
                continue
        cid = parts[2] if len(parts) > 2 and CHANNEL_ID_RE.match(parts[2] or "") else ""
        if not cid:
            m = re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", url)
            cid = m.group(1) if m else ""
        channels.append({"name": parts[0], "url": url, "channel_id": cid})
    return channels


def summary_exists(video_id):
    if not os.path.isdir(SUMMARY_DIR):
        return False
    for day in os.listdir(SUMMARY_DIR):
        if os.path.exists(os.path.join(SUMMARY_DIR, day, video_id + ".md")):
            return True
    return False
