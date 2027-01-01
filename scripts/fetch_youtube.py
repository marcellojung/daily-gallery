#!/usr/bin/env python3
"""맥에서 실행: channels.md의 채널 RSS를 확인해 새 영상을 youtube/queue/<id>.json으로 쌓는다.

요약은 Claude 예약 작업이 queue를 읽어서 youtube/summaries/<날짜>/<id>.md로 저장한다.
yt-dlp가 설치돼 있으면 자막(자동 자막 포함)도 함께 저장해 요약 품질을 높인다.

사용:  python3 scripts/fetch_youtube.py            # 일반 실행
       python3 scripts/fetch_youtube.py --lookback 48   # 최근 48시간까지 확인
테스트용: DG_FEED_DIR=<폴더> 를 주면 네트워크 대신 <폴더>/<채널ID>.xml(긴 영상 목록은 <채널ID>.long.xml)을 읽는다.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import osdep  # noqa: E402
from common import (CHANNELS_MD, DATA_DIR, KST, QUEUE_DIR, ROOT, VIDEO_ID_RE, ensure_dirs,  # noqa: E402
                    load_json, now_kst, parse_channels, save_json, summary_exists)

NS = {"a": "http://www.w3.org/2005/Atom",
      "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}
SEEN_PATH = os.path.join(DATA_DIR, "youtube_seen.json")
BACKFILL_PATH = os.path.join(DATA_DIR, "channel_backfill.json")  # 처음 가져온 채널 기록
BACKFILL_HOURS = 72  # 새로 추가한 채널은 처음 한 번 최근 3일치까지 가져온다
CACHE_PATH = os.path.join(DATA_DIR, "channel_cache.json")
STATUS_PATH = os.path.join(DATA_DIR, "fetch_status.json")
CHANNEL_STATE_PATH = os.path.join(DATA_DIR, "channel_state.json")  # 채널별 마지막 성공·실패 기록
CATCHUP_MAX_HOURS = 24 * 7  # 수집이 계속 실패했던 채널은 마지막 성공 이후 영상을 최대 7일치까지 따라잡는다
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
MAX_TRANSCRIPT = 60000  # 한국어 기준. 같은 말도 글자가 더 드는 다른 언어는 두 배까지


def log(msg):
    line = "[%s] %s" % (now_kst().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        with open(os.path.join(DATA_DIR, "fetch.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


CURL_RETRY_WAITS = (3, 10)  # 실패하면 이만큼 쉬고 다시 (모두 3번 시도)


def curl(url, timeout=25):
    """macOS 기본 curl 사용(파이썬 인증서 문제 회피). HTTP 오류 페이지는 내용으로 쓰지 않고 실패로 본다.

    유튜브 RSS는 멀쩡한 채널에도 가끔 404·500 오류 페이지를 주므로 404도 잠깐 쉬었다 다시 받아 본다.
    429(요청 제한)와 401·403(거절)은 바로 다시 물어도 소용없어 그대로 실패로 둔다.
    """
    for i in range(len(CURL_RETRY_WAITS) + 1):
        r = subprocess.run(["curl", "-sSL", "--max-time", str(timeout), "-A", UA,
                            "-H", "Accept-Language: ko-KR,ko;q=0.9", "-w", "\n%{http_code}", url],
                           capture_output=True)
        code = ""
        if r.returncode != 0:
            err = "curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:200])
        else:
            body, _, code = r.stdout.decode("utf-8", "ignore").rpartition("\n")
            if code.startswith("2"):
                return body
            err = "HTTP %s" % code
        if code in ("401", "403", "429") or i == len(CURL_RETRY_WAITS):
            raise RuntimeError(err)
        time.sleep(CURL_RETRY_WAITS[i])


def resolve_channel_id(url):
    html = curl(url)
    for pat in (r'"externalId":"(UC[A-Za-z0-9_-]{22})"',
                r'<meta itemprop="identifier" content="(UC[A-Za-z0-9_-]{22})"',
                r'channel_id=(UC[A-Za-z0-9_-]{22})',
                r'"browseId":"(UC[A-Za-z0-9_-]{22})"'):
        m = re.search(pat, html)
        if m:
            return m.group(1)
    return ""


def read_feed(channel_id, long_only=False):
    """채널의 최근 영상 15개. long_only면 쇼츠·라이브를 뺀 긴 영상만 (채널ID의 UC를 UULF로 바꾼 재생목록)"""
    test_dir = os.environ.get("DG_FEED_DIR")
    if test_dir:
        with open(os.path.join(test_dir, channel_id + (".long.xml" if long_only else ".xml")), encoding="utf-8") as f:
            return f.read()
    return curl("https://www.youtube.com/feeds/videos.xml?" + ("playlist_id=UULF" + channel_id[2:] if long_only else "channel_id=" + channel_id))


def recent_videos(channel_id, since, name=""):
    """(최근 영상 목록, 다 못 읽었으면 그 이유). 피드는 15개뿐이라 쇼츠를 많이 올리는 채널은 긴 영상이 하루 만에 밀려난다.
    쇼츠가 섞인 15개가 since까지 거슬러 가지 못할 때만 긴 영상 목록을 한 번 더 읽어 합친다."""
    vids = parse_feed(read_feed(channel_id))
    times = [t for t in (parse_time(v["published"]) for v in vids) if t]
    if not any(v["is_short"] for v in vids) or (times and min(times) <= since):
        return vids, ""
    try:
        have = {v["id"] for v in vids}
        return vids + [v for v in parse_feed(read_feed(channel_id, long_only=True)) if v["id"] not in have], ""
    except (RuntimeError, ET.ParseError) as exc:
        if str(exc) == "HTTP 404":  # 긴 영상이 하나도 없는 채널
            log("긴 영상 목록이 없어요 [%s]" % (name or channel_id))
            return vids, ""
        return vids, "긴 영상 목록을 읽지 못했어요: %s" % exc


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", NS):
        vid = (e.findtext("yt:videoId", "", NS) or "").strip()
        if not VIDEO_ID_RE.match(vid):
            continue
        link = e.find("a:link", NS)
        href = link.get("href", "") if link is not None else ""
        group = e.find("media:group", NS)
        desc = group.findtext("media:description", "", NS) if group is not None else ""
        out.append({
            "id": vid,
            "title": (e.findtext("a:title", "", NS) or "").strip(),
            "published": (e.findtext("a:published", "", NS) or "").strip(),
            "link": href,
            "is_short": "/shorts/" in href,
            "description": (desc or "").strip(),
        })
    return out


def parse_time(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(KST)
    except ValueError:
        return None


def find_ytdlp():
    if osdep.WIN:
        return osdep.tool("yt-dlp") or None
    home = os.path.expanduser("~")
    cands = [shutil.which("yt-dlp"), "/opt/homebrew/bin/yt-dlp", "/usr/local/bin/yt-dlp",
             os.path.join(home, ".local/bin/yt-dlp")]
    cands += sorted(glob.glob(os.path.join(home, "Library/Python/*/bin/yt-dlp")), reverse=True)
    for p in cands:
        if p and os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return None


def vtt_to_text(vtt):
    lines, last = [], None
    for raw in vtt.splitlines():
        s = raw.strip()
        if not s or s == "WEBVTT" or "-->" in s or s.startswith(("Kind:", "Language:", "NOTE")) or s.isdigit():
            continue
        s = re.sub(r"<[^>]+>", "", s).strip()
        if not s or s == last or (lines and s in lines[-3:]):
            continue
        lines.append(s)
        last = s
    return " ".join(lines)


# 자막 요청 줄이기: 먼저 자막 목록만 보고(pick_track) 영상마다 하나만 받는다. 영상 사이에 쉬고, 429면 잠시 기다렸다 한 번 더.
# 유튜브가 그 자리에서 만드는 번역 자막(ko로 나와도 영어·스페인어 더빙을 옮긴 것일 수 있음)은 429를 부르고 내용도 틀리기 쉬워 받지 않는다.
SUB_GAP_SEC = 4          # 자막 요청 사이 간격
RETRY_WAIT_SEC = 45      # 429(요청 너무 많음)를 받으면 기다릴 시간
_last_sub_request = [0.0]
_rate_limited = [False]  # 이번 실행에서 재시도해도 429면 남은 영상은 자막을 건너뛴다(다음 업데이트에서 다시 시도)

# fetch_transcript가 마지막으로 끝난 이유. 다시 시도 횟수는 "none"(자막이 정말 없음)일 때만 센다.
#   ok: 받음 / none: 자막 없음 / limited: 429로 못 받음(또는 이번 실행은 429라 건너뜀) / error: 네트워크 등 다른 문제
last_status = ["ok"]

# ---------- 브라우저 로그인 정보(쿠키) ----------
# 로그인한 브라우저의 유튜브 쿠키로 자막을 요청하면 429(요청 제한)를 덜 받는다.
# settings.json의 "youtube_cookies_browser":
#   "auto"   — 쿠키 파일이 실제로 있는 브라우저를 Safari(읽을 수 있을 때) → Chrome → Whale → Brave → Edge → Vivaldi → Firefox
#              순으로 쓰고, 읽기에 실패하면 다음 브라우저로 넘어간다
#   "off"    — 쓰지 않음
#   "chrome", "safari", "whale", "chrome:Profile 1" … — 그 브라우저(·프로필)를 쓴다 (yt-dlp --cookies-from-browser 값)
SETTINGS_PATH = os.path.join(ROOT, "settings.json")
COOKIE_STATE_PATH = os.path.join(DATA_DIR, "yt_cookies_state.json")  # 쿠키 읽기가 실패한 브라우저는 하루 쉬었다 다시 시도
COOKIE_COOLDOWN_HOURS = 24


def _home():
    return os.path.expanduser("~")


def _has_file(base, names, depth=3):
    """base 아래(깊이 depth까지)에 names 중 하나라는 이름의 파일이 있는지."""
    if not os.path.isdir(base):
        return False
    base_depth = base.rstrip(os.sep).count(os.sep)
    denied = []

    def _err(exc):
        if isinstance(exc, PermissionError):
            denied.append(exc)
    for cur, dirs, files in os.walk(base, onerror=_err):
        if any(n in files for n in names):
            return True
        if cur.count(os.sep) - base_depth >= depth:
            dirs[:] = []
        else:  # 캐시 폴더는 크고 쿠키와 상관없으니 건너뛴다
            dirs[:] = [d for d in dirs if d not in ("Cache", "Code Cache", "GPUCache", "Service Worker", "IndexedDB")]
    if denied:
        log("브라우저 폴더를 읽을 권한이 없어요: %s — 시스템 설정 → 개인정보 보호 및 보안 → 전체 디스크 접근에서 "
            "'데일리 갤러리' 앱을 켜 주세요" % base)
    return False


def _detect_browsers():
    """쿠키 파일이 실제로 있는 브라우저들 (yt-dlp --cookies-from-browser 이름). 앞쪽이 우선."""
    home = _home()
    if osdep.WIN:  # 윈도우의 크롬·엣지 쿠키는 다른 프로그램이 풀 수 없게 잠겨 있어서 파이어폭스만 쓴다
        return ["firefox"] if _has_file(os.path.join(os.environ.get("APPDATA", ""), "Mozilla", "Firefox", "Profiles"), ("cookies.sqlite",)) else []
    found = []
    safari = os.path.join(home, "Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies")
    try:  # Safari 쿠키는 '전체 디스크 접근' 권한이 있어야 읽힌다. 열어 봐서 되면 쓴다(키체인 창이 뜨지 않음).
        with open(safari, "rb") as f:
            f.read(4)
        found.append("safari")
    except OSError:
        pass
    app = os.path.join(home, "Library/Application Support")
    for name, rel, files in (("chrome", "Google/Chrome", ("Cookies",)), ("whale", "Naver/Whale", ("Cookies",)),
                             ("brave", "BraveSoftware/Brave-Browser", ("Cookies",)), ("edge", "Microsoft Edge", ("Cookies",)),
                             ("vivaldi", "Vivaldi", ("Cookies",)), ("firefox", "Firefox/Profiles", ("cookies.sqlite",))):
        # 폴더만 있고 쿠키 파일이 없으면(설치만 하고 안 쓴 브라우저) 건너뛴다
        if _has_file(os.path.join(app, rel), files):
            found.append(name)
    return found


def _cookie_state():
    st = load_json(COOKIE_STATE_PATH, {}) or {}
    if "browser" in st:  # 예전 형식 {"browser", "failed_at", "error"}
        st = {"failed": {st["browser"]: {"failed_at": st.get("failed_at", ""), "error": st.get("error", "")}}}
    st.setdefault("failed", {})
    return st


def _cooling(browser, st):
    rec = st["failed"].get(browser)
    if not rec:
        return False
    try:
        return now_kst() - datetime.fromisoformat(rec["failed_at"]) < timedelta(hours=COOKIE_COOLDOWN_HOURS)
    except (KeyError, ValueError):
        return False


_cookie_candidates = [None]  # 이번 실행에서 차례로 써 볼 브라우저 목록


def cookie_browser():
    """자막 요청에 쓸 브라우저 이름(yt-dlp --cookies-from-browser 값). 안 쓰면 ""."""
    if _cookie_candidates[0] is None:
        setting = str(load_json(SETTINGS_PATH, {}).get("youtube_cookies_browser", "auto") or "off").strip()
        if setting.lower() in ("off", "none", "no", "false", ""):
            cands = []
        elif setting.lower() == "auto":
            cands = _detect_browsers()
            if not cands:
                log("브라우저 로그인 정보: 쿠키를 읽을 수 있는 브라우저를 찾지 못했어요 (settings.json에서 직접 지정할 수 있어요)")
        else:
            cands = [setting]
        st = _cookie_state()
        keep = []
        for b in cands:
            if _cooling(b, st):
                log("브라우저 로그인 정보(%s): 지난번에 읽지 못해 %d시간 동안 쓰지 않아요 — %s"
                    % (b, COOKIE_COOLDOWN_HOURS, st["failed"][b].get("error", "")[:120]))
            else:
                keep.append(b)
        _cookie_candidates[0] = keep
        if keep:
            log("자막 요청에 브라우저 로그인 정보 사용: %s" % keep[0])
    return _cookie_candidates[0][0] if _cookie_candidates[0] else ""


def _cookie_error(err):
    e = err.lower()
    return any(k in e for k in ("cookie", "keyring", "keychain", "safe storage", "operation not permitted",
                                "could not find", "unsupported browser", "failed to decrypt", "sqlite"))


def _give_up_cookies(browser, err):
    """이 브라우저는 이번 실행에서 빼고 24시간 쉰다. 다음 후보가 있으면 그것으로 넘어간다."""
    log("브라우저 로그인 정보(%s)를 읽지 못했어요: %s" % (browser, err[:200]))
    cands = _cookie_candidates[0] or []
    if browser in cands:
        cands.remove(browser)
    log("→ 다음 브라우저로 시도: %s" % cands[0] if cands else "→ 쿠키 없이 요청해요")
    try:
        st = _cookie_state()
        st["failed"][browser] = {"failed_at": now_kst().isoformat(timespec="seconds"), "error": err[:300]}
        save_json(COOKIE_STATE_PATH, st)
    except OSError:
        pass


_version_logged = [False]


def _log_version(ytdlp):
    if _version_logged[0]:
        return
    _version_logged[0] = True
    try:
        r = subprocess.run([ytdlp, "--version"], capture_output=True, timeout=30)
        log("yt-dlp 버전 %s" % (r.stdout or b"").decode().strip())
    except (subprocess.SubprocessError, OSError):
        pass


def _sub_wait():
    gap = time.time() - _last_sub_request[0]
    if gap < SUB_GAP_SEC:
        time.sleep(SUB_GAP_SEC - gap)
    _last_sub_request[0] = time.time()


def _ytdlp_run(ytdlp, args):
    """yt-dlp를 한 번 돌려 (결과, 마지막 오류 줄)을 돌려준다. 브라우저 로그인 정보를 읽지 못하면 다음 브라우저나 없이 다시 한다."""
    browser = cookie_browser()
    while True:
        _sub_wait()
        cmd = [ytdlp, "--skip-download", "--ignore-no-formats-error", "--retries", "2", "-q"]
        if browser:
            cmd += ["--cookies-from-browser", browser]
        try:
            # 쿠키를 쓸 때는 키체인 확인 창 등에서 멈출 수 있으니 짧게 끊는다
            r = subprocess.run(cmd + args, capture_output=True, timeout=90 if browser else 180)
        except subprocess.TimeoutExpired:
            if browser:
                _give_up_cookies(browser, "시간 초과 (키체인 접근 허용 창이 떠 있었을 수 있어요)")
                browser = cookie_browser()
                continue
            raise
        lines = (r.stderr or b"").decode("utf-8", "ignore").strip().splitlines()
        if browser and r.returncode != 0 and _cookie_error(" ".join(lines[-5:])):
            _give_up_cookies(browser, lines[-1])
            browser = cookie_browser()
            continue
        return r, (lines[-1] if lines else "")


def _patient(ytdlp, args):
    """429면 잠시 기다렸다 한 번 더. 그래도 막히면 이번 실행의 남은 영상은 건너뛴다."""
    r, err = _ytdlp_run(ytdlp, args)
    if r.returncode != 0 and "429" in err:
        log("유튜브 요청 제한(429) — %d초 기다렸다 다시 시도" % RETRY_WAIT_SEC)
        time.sleep(RETRY_WAIT_SEC)
        r, err = _ytdlp_run(ytdlp, args)
        if r.returncode != 0 and "429" in err:
            _rate_limited[0] = True
    return r, err


def pick_track(info):
    """yt-dlp가 알려 준 자막 목록에서 받을 것 하나를 고른다: (자동 자막인지, 이름, 언어). 없으면 None.

    올린 사람이 넣은 한국어 → 올린 사람이 넣은 원래 언어 → 원래 말한 언어의 자동 자막 → 한국어·영어 등 남은 원본 자동 자막 → 올린 사람이 넣은 다른 언어.
    자동 자막은 이름이 '-orig'로 끝나는 것(번역하지 않은 것)만 본다. 더빙이 있는 영상은 언어마다 하나씩 있다.
    """
    def base(code):
        return str(code or "").split("-")[0].lower()
    manual = [k for k in (info.get("subtitles") or {}) if k != "live_chat"]
    auto = [k for k in (info.get("automatic_captions") or {}) if k.endswith("-orig")]
    # 더빙이 있으면 원래 소리에만 10이 붙는다. info["language"]는 더빙 언어일 때가 있어 마지막에 본다
    spoken = {base(f.get("language")) for f in info.get("formats") or [] if f.get("language") and (f.get("language_preference") or -1) >= 10}
    spoken = spoken or {base(info.get("language"))}
    for is_auto, names, langs in ((False, manual, {"ko"}), (False, manual, spoken), (True, auto, spoken), (True, auto, {"ko"}), (True, auto, {"en"})):
        for k in sorted(names, key=len):
            if base(k) in langs:
                return is_auto, k, base(k)
    for is_auto, names in ((True, auto), (False, manual)):
        if names:
            return is_auto, sorted(names)[0], base(sorted(names)[0])
    return None


def fetch_transcript(ytdlp, video_id, convert=None):
    """(자막 텍스트, 언어)를 돌려준다. 끝난 이유는 last_status[0]에 남는다. convert: vtt를 글로 바꾸는 함수(기본 vtt_to_text)"""
    last_status[0] = "error"
    if not ytdlp:
        return "", ""
    if _rate_limited[0]:
        last_status[0] = "limited"
        log("자막 건너뜀 %s: 유튜브 요청 제한(429) 중 — 다음 업데이트에서 다시 시도" % video_id)
        return "", ""
    _log_version(ytdlp)
    tmp = tempfile.mkdtemp(prefix="dg-sub-")
    try:
        # 1) 자막 목록 보기  2) 고른 것 하나만 받기 (목록을 다시 묻지 않게 1의 답을 넘긴다)
        r, err = _patient(ytdlp, ["-J", "https://www.youtube.com/watch?v=" + video_id])
        info = None
        if r.returncode == 0:
            try:
                info = json.loads(r.stdout.decode("utf-8", "ignore"))
            except ValueError:
                err = "자막 목록을 읽지 못했어요"
        track, files = pick_track(info) if info else None, []
        if track:
            path = os.path.join(tmp, "info.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(info, f)
            r, err = _patient(ytdlp, ["--load-info-json", path, "--write-auto-subs" if track[0] else "--write-subs",
                                      "--sub-langs", "^%s$" % re.escape(track[1]), "--sub-format", "vtt", "-o", os.path.join(tmp, "%(id)s.%(ext)s")])
            files = glob.glob(os.path.join(tmp, "*.vtt"))
        if not files:
            last_status[0] = "limited" if _rate_limited[0] else "none" if info and not track else "error"
            log("자막 없음 %s: %s" % (video_id, ("올라온 자막이 없어요" if last_status[0] == "none" else err or "자막 파일이 없어요")[:200]))
            return "", ""
        with open(files[0], encoding="utf-8", errors="ignore") as f:
            text = (convert or vtt_to_text)(f.read())
        last_status[0] = "ok" if text.strip() else "none"
        return text[:MAX_TRANSCRIPT * (1 if track[2] == "ko" else 2)], track[2]
    except (subprocess.SubprocessError, OSError) as exc:
        log("자막 가져오기 실패 %s: %s" % (video_id, exc))
        return "", ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cleanup_queue():
    for path in glob.glob(os.path.join(QUEUE_DIR, "*.json")):
        vid = os.path.basename(path)[:-5]
        if summary_exists(vid):
            try:
                os.remove(path)
            except OSError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--lookback", type=int, default=24, help="몇 시간 전 영상까지 볼지 (기본 24)")
    ap.add_argument("--include-shorts", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--only-failed", action="store_true", help="지난 수집에서 실패한 채널만 다시 수집")
    args = ap.parse_args(argv)

    ensure_dirs()
    seen = set(load_json(SEEN_PATH, []))
    cache = load_json(CACHE_PATH, {})
    backfilled = load_json(BACKFILL_PATH, {})
    ch_state = load_json(CHANNEL_STATE_PATH, {})
    lookback = args.lookback
    cutoff = now_kst() - timedelta(hours=lookback)
    ytdlp = find_ytdlp()

    with open(CHANNELS_MD, encoding="utf-8") as f:
        channels = parse_channels(f.read())
    prev_status = load_json(STATUS_PATH, {}) or {}
    if args.only_failed:
        failed = {c.get("name") for c in prev_status.get("channels", []) if not c.get("ok")}
        failed |= {n for n, st in ch_state.items() if st.get("last_error")}
        channels = [c for c in channels if c["name"] in failed]
    status = {"ran_at": now_kst().isoformat(), "yt_dlp": bool(ytdlp), "channels": [], "queued": [],
              "retry": bool(args.only_failed)}
    log("%s: 채널 %d개, 최근 %d시간, yt-dlp %s" % ("실패 채널 다시 수집" if args.only_failed else "수집 시작",
                                             len(channels), lookback, "있음" if ytdlp else "없음"))

    for ch in channels:
        cs = {"name": ch["name"], "ok": False, "new": 0}
        try:
            cid = ch["channel_id"] or cache.get(ch["url"], "")
            if not cid:
                cid = resolve_channel_id(ch["url"])
                if not cid:
                    raise RuntimeError("채널ID를 찾지 못했어요. channels.md에 UC로 시작하는 ID를 직접 적어주세요.")
                cache[ch["url"]] = cid
            cs["channel_id"] = cid
            first = cid not in backfilled
            ch_cutoff = min(cutoff, now_kst() - timedelta(hours=BACKFILL_HOURS)) if first else cutoff
            # 지난번 수집이 실패했으면 마지막 성공 시각(1시간 여유)부터 따라잡는다 (최대 7일)
            last_ok = parse_time((ch_state.get(ch["name"]) or {}).get("last_ok_at") or "")
            if last_ok is not None:
                ch_cutoff = min(ch_cutoff, max(last_ok - timedelta(hours=1), now_kst() - timedelta(hours=CATCHUP_MAX_HOURS)))
            vids, missed = recent_videos(cid, ch_cutoff, ch["name"])
            for v in vids:
                if summary_exists(v["id"]) or os.path.exists(os.path.join(QUEUE_DIR, v["id"] + ".json")):
                    continue
                if v["id"] in seen and not first:
                    continue
                if v["is_short"] and not args.include_shorts:
                    seen.add(v["id"])
                    continue
                pub = parse_time(v["published"])
                if pub is None or pub < ch_cutoff:
                    seen.add(v["id"])  # 오래된 영상은 다시 보지 않음
                    continue
                transcript, lang = fetch_transcript(ytdlp, v["id"])
                item = {
                    "id": v["id"], "channel": ch["name"], "channel_id": cid,
                    "title": v["title"],
                    "url": "https://www.youtube.com/watch?v=" + v["id"],
                    "published": pub.isoformat(),
                    "description": v["description"][:6000],
                    "transcript": transcript, "transcript_lang": lang,
                    "queued_at": now_kst().isoformat(),
                }
                save_json(os.path.join(QUEUE_DIR, v["id"] + ".json"), item)
                seen.add(v["id"])
                cs["new"] += 1
                status["queued"].append({"id": v["id"], "channel": ch["name"], "title": v["title"],
                                         "transcript": bool(transcript)})
                log("새 영상: [%s] %s (%s)" % (ch["name"], v["title"], "자막 있음" if transcript else "설명만"))
            if missed:  # 읽은 것은 담아 두고, 실패로 남겨 다음에 이어서 따라잡는다
                raise RuntimeError(missed)
            cs["ok"] = True
            ch_state[ch["name"]] = {"last_ok_at": now_kst().isoformat(timespec="seconds"), "last_error": "", "fails": 0}
            if first:
                backfilled[cid] = now_kst().isoformat(timespec="seconds")
                if cs["new"]:
                    log("새 채널 [%s]: 최근 %d시간 영상까지 가져옴" % (ch["name"], BACKFILL_HOURS))
        except Exception as exc:  # 채널 하나 실패해도 나머지는 계속
            cs["error"] = str(exc)[:300]
            st = ch_state.get(ch["name"]) or {}
            ch_state[ch["name"]] = {"last_ok_at": st.get("last_ok_at", ""), "last_error": cs["error"],
                                    "last_error_at": now_kst().isoformat(timespec="seconds"),
                                    "fails": int(st.get("fails", 0)) + 1}
            cs["fails"] = ch_state[ch["name"]]["fails"]
            log("채널 실패 [%s]: %s" % (ch["name"], exc))
        status["channels"].append(cs)

    save_json(SEEN_PATH, sorted(seen))
    save_json(BACKFILL_PATH, backfilled)
    save_json(CACHE_PATH, cache)
    save_json(CHANNEL_STATE_PATH, ch_state)
    cleanup_queue()
    if args.only_failed and prev_status.get("channels"):
        # 다시 수집한 채널만 결과를 바꾸고 나머지 채널의 지난 결과는 그대로 둔다
        redone = {c["name"]: c for c in status["channels"]}
        merged = [redone.pop(c.get("name"), c) for c in prev_status["channels"]]
        merged += list(redone.values())
        status = dict(status, channels=merged, ran_at=status["ran_at"])
    save_json(STATUS_PATH, status)
    log("수집 끝: 새 영상 %d개" % len(status["queued"]))

    if not args.no_build:
        import build
        build.main()
    return status


if __name__ == "__main__":
    main()
