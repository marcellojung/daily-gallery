"""daily-gallery 공용 경로·도우미 (Python 3.9 호환, 표준 라이브러리만 사용)."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import osdep  # noqa: E402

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


def mac_notify(text, title="데일리 갤러리", go=None):
    """맥·윈도우 알림 하나. go = 누르면 갈 곳(화면 주소나 종목 기호). 보냈으면 보낸 방법, 못 보냈으면 "" (osdep.notify)"""
    return osdep.notify(text, title, go)


def go_to(syms):
    """알림을 누르면 갈 곳: 한 종목 이야기면 그 종목 창, 여럿이면 투자 탭 종합"""
    syms = set(syms)
    return syms.pop() if len(syms) == 1 else "#invest/all"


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


# ---------------------------------------------------------------- 설정 (settings.json · 관리 탭)
# 관리 탭이 이 목록으로 설정 화면을 만든다. 값은 settings.json에 저장되고, 없는 값은 기본값을 쓴다.
# type: bool / int / float / times(["08:00", ...]) / select / tabs
SETTINGS_PATH = os.path.join(ROOT, "settings.json")
SETTINGS_SCHEMA = [
    # 유튜브·블로그 수집
    {"key": "auto_update", "group": "수집·요약", "label": "자동 수집 켜기", "type": "bool", "default": True,
     "help": "정해진 시각에 새 영상·글을 확인하고 요약해요. 끄면 '지금 업데이트'로만 돌아요. (앱이 launchd 예약을 등록·해제)"},
    {"key": "update_times", "group": "수집·요약", "label": "자동 수집 시각", "type": "times", "default": ["08:00", "16:30"],
     "help": "한국시간, 쉼표로 여러 개. 맥이 잠자기였으면 깨어난 뒤 30분 안에 따라잡아요."},
    {"key": "collect_youtube", "group": "수집·요약", "label": "유튜브 새 영상 수집", "type": "bool", "default": True},
    {"key": "collect_blogs", "group": "수집·요약", "label": "블로그 새 글 수집", "type": "bool", "default": True},
    {"key": "summary_max", "group": "수집·요약", "label": "한 번에 요약할 최대 개수", "type": "int", "default": 40, "min": 5, "max": 100, "unit": "개",
     "help": "하나에 15초쯤 걸려요. 넘친 것은 30분마다 이어서 요약해요(자동 수집이 켜져 있을 때)."},
    {"key": "lookback_hours", "group": "수집·요약", "label": "몇 시간 전 영상·글까지 볼지", "type": "int", "default": 24, "min": 6, "max": 168, "unit": "시간"},
    {"key": "auto_retry_max", "group": "수집·요약", "label": "수집 실패 시 자동 재시도 횟수", "type": "int", "default": 3, "min": 0, "max": 6, "unit": "번"},
    {"key": "auto_retry_gap_min", "group": "수집·요약", "label": "자동 재시도 간격", "type": "int", "default": 25, "min": 25, "max": 180, "unit": "분",
     "help": "launchd가 30분마다 깨우므로 실제 간격은 30분 단위로 맞춰져요."},
    {"key": "transcript_upgrade", "group": "수집·요약", "label": "설명 기반 요약을 자막으로 다시 요약", "type": "bool", "default": True},
    {"key": "transcript_upgrade_days", "group": "수집·요약", "label": "자막 다시 받아 볼 기간", "type": "int", "default": 7, "min": 1, "max": 30, "unit": "일"},
    {"key": "transcript_upgrade_max", "group": "수집·요약", "label": "업데이트 한 번에 자막 재요약 개수", "type": "int", "default": 6, "min": 0, "max": 30, "unit": "개"},
    {"key": "youtube_cookies_browser", "group": "수집·요약", "label": "자막 요청에 쓸 브라우저 로그인", "type": "select", "default": "auto",
     "options": ["auto", "chrome", "safari", "whale", "brave", "edge", "firefox", "off"],
     "help": "유튜브 429(요청 제한)를 줄여요. Chrome 계열은 처음에 키체인 허용 창이 떠요."},
    {"key": "blog_archive", "group": "수집·요약", "label": "블로그 지난 글 보관·인사이트 노트", "type": "bool", "default": True},
    {"key": "blog_archive_fetch", "group": "수집·요약", "label": "업데이트 한 번에 보관할 글 수", "type": "int", "default": 120, "min": 0, "max": 500, "unit": "개"},
    {"key": "blog_archive_digest_batches", "group": "수집·요약", "label": "업데이트 한 번에 요약 묶음 수 (8개씩)", "type": "int", "default": 6, "min": 0, "max": 30, "unit": "묶음"},
    # 투자 시세
    {"key": "market_period_sec", "group": "투자 시세", "label": "시세 갱신 주기", "type": "int", "default": 60, "min": 30, "max": 1800, "unit": "초",
     "help": "한투는 1번 갱신에 약 100번 조회해요(초당 20건 제한 안). 30초보다 짧게는 안 돼요."},
    {"key": "market_background", "group": "투자 시세", "label": "투자 탭을 안 볼 때도 갱신", "type": "bool", "default": False,
     "help": "앱이 열려 있으면 다른 탭에 있어도 주기마다 받아요. 끄면 투자 탭을 볼 때만."},
    {"key": "market_news_sec", "group": "투자 시세", "label": "뉴스 갱신 주기", "type": "int", "default": 1800, "min": 300, "max": 7200, "unit": "초",
     "help": "기본 30분(1800초). 분류(국내·해외·금리·원자재·가상자산·관심종목)마다 이 주기로 새로 받는데, 한 번에 한 분류씩 1분 이상 간격을 두고 차례로 받아요. 못 받은 분류는 5분 뒤 다시."},
    {"key": "source_kis", "group": "투자 시세", "label": "한국투자증권 API 쓰기", "type": "bool", "default": True, "help": "kis.env에 키가 있을 때만 동작해요."},
    {"key": "source_upbit", "group": "투자 시세", "label": "업비트(가상자산) 쓰기", "type": "bool", "default": True},
    {"key": "source_yahoo", "group": "투자 시세", "label": "Yahoo로 나머지 받기", "type": "bool", "default": True, "help": "한투 키가 없거나 한투에서 못 받은 종목을 받아요. 비공식이라 자주 막혀요(429)."},
    {"key": "market_yahoo_sec", "group": "투자 시세", "label": "Yahoo 조회 간격", "type": "int", "default": 180, "min": 60, "max": 3600, "unit": "초"},
    {"key": "market_yahoo_pause_sec", "group": "투자 시세", "label": "Yahoo 429 뒤 쉬는 시간", "type": "int", "default": 900, "min": 60, "max": 7200, "unit": "초"},
    {"key": "kis_interval", "group": "투자 시세", "label": "한투 요청 사이 최소 간격", "type": "float", "default": 0.08, "min": 0.06, "max": 1.0, "unit": "초",
     "help": "kis-autotrader와 같은 앱키를 쓰면 조금 늘려 두세요(0.1~0.2)."},
    {"key": "trade_signals", "group": "투자 시세", "label": "매매 신호 보기", "type": "bool", "default": True,
     "help": "관심종목의 일봉으로 120일선 지지·구름 진입·거래량 돌파를 찾아요. 보여 주기만 하고 주문은 하지 않아요."},
    {"key": "alert_signals", "group": "투자 시세", "label": "새 매매 신호 알림", "type": "bool", "default": True,
     "help": "새 신호가 나오면 맥 알림으로 알려요(종목·신호마다 하루 한 번). 가격 알림은 종목을 눌러 여는 창에서 정해요."},
    {"key": "alert_dart", "group": "투자 시세", "label": "새 공시 알림", "type": "bool", "default": True,
     "help": "관심종목(국내)에 새 공시가 올라오면 맥 알림으로 알려요. 평일 7~20시에 30분마다 확인하고, keys.env에 OPENDART_API_KEY가 있어야 해요."},
    {"key": "morning_brief", "group": "투자 시세", "label": "내 종목 아침 브리핑", "type": "bool", "default": True,
     "help": "아침 자동 수집이 끝나면 관심종목에 밤사이 생긴 일(큰 등락·새 신호·새 공시·다룬 요약)을 모아 맥 알림으로 한 번 알려요. 종합 화면 위에서 하루 동안 볼 수 있어요."},
    {"key": "briefing_read", "group": "투자 시세", "label": "모닝브리핑 읽고 신호와 비교", "type": "bool", "default": True,
     "help": "settings.json의 briefing에 적은 채널에 새 모닝브리핑이 올라오면 Claude가 읽어(하루 한 번, 1분쯤) '신호' 화면의 계산과 견줘요. 자동 수집이 켜져 있어야 해요."},
    {"key": "crypto_top", "group": "투자 시세", "label": "가상자산 히트맵·순위 코인 수", "type": "int", "default": 30, "min": 10, "max": 60, "unit": "개"},
    # 부동산 (투자 탭 '부동산')
    {"key": "realestate_sec", "group": "부동산", "label": "실거래가 갱신 주기", "type": "int", "default": 21600, "min": 1800, "max": 86400, "unit": "초",
     "help": "기본 6시간. 투자 탭 '부동산'을 열 때 이 시간이 지났으면 관심 지역 실거래가를 다시 받아요(신고는 하루 한 번쯤 반영돼요)."},
    {"key": "realestate_months", "group": "부동산", "label": "실거래 추이 기간", "type": "int", "default": 13, "min": 3, "max": 36, "unit": "개월",
     "help": "처음 넣은 지역은 이 기간을 한 번에 받고, 그 뒤엔 이번 달·지난달만 자주(지난 달들은 7일에 한 번) 받아요."},
    # 뉴스 스탠드
    {"key": "newsstand_auto", "group": "뉴스 스탠드", "label": "자동으로 발행", "type": "bool", "default": True,
     "help": "맥이 켜져 있으면 발행 시각이 지나고 30분 안에 만들어요(자동 수집이 켜져 있어야 맥이 30분마다 깨요). 꺼도 뉴스 스탠드 탭을 열면 그때 만들어요."},
    {"key": "newsstand_times", "group": "뉴스 스탠드", "label": "발행 시각 (업데이트 주기)", "type": "times", "default": ["06:00"],
     "help": "한국시간, 쉼표로 여러 개. 06:00 하나면 하루 한 번, '06:00, 12:00, 18:00'이면 그때마다 오늘 신문을 새로 찍어요(1판·2판·3판). 첫 시각 전에는 어제 신문."},
    {"key": "newsstand_keep_days", "group": "뉴스 스탠드", "label": "지난 호 보관 기간", "type": "int", "default": 120, "min": 7, "max": 3650, "unit": "일"},
    # 화면
    {"key": "tabs", "group": "화면", "label": "보이는 탭", "type": "tabs", "default": {"invest": True, "news": True, "yt": True, "ideas": True, "leave": True},
     "options": [["invest", "투자"], ["news", "뉴스 스탠드"], ["yt", "유튜브·블로그"], ["ideas", "내 아이디어"], ["leave", "플래너"]],
     "help": "관리 탭은 항상 보여요."},
    {"key": "theme", "group": "화면", "label": "화면 밝기", "type": "select", "default": "system", "options": ["system", "light", "dark"],
     "labels": {"system": "시스템 설정 따라 (맥 라이트·다크 모드)", "light": "라이트", "dark": "다크"},
     "help": "모든 탭(투자 탭 포함)에 같이 적용돼요. 위쪽 오른쪽 ◐ 버튼으로도 바꿀 수 있어요."},
    {"key": "start_tab", "group": "화면", "label": "앱을 열 때 첫 화면", "type": "select", "default": "invest",
     "options": ["invest", "news", "yt", "ideas", "leave"]},
]
for _s in SETTINGS_SCHEMA:  # 윈도우에서는 '맥 알림' 같은 말을 바꿔 보여 준다
    _s["label"], _s["help"] = osdep.words(_s["label"]), osdep.words(_s.get("help", ""))
    if "labels" in _s:
        _s["labels"] = {k: osdep.words(v) for k, v in _s["labels"].items()}
SETTINGS_DEFAULTS = {s["key"]: s["default"] for s in SETTINGS_SCHEMA}


def settings():
    """settings.json + 기본값. 잘못된 값은 기본값으로."""
    raw = load_json(SETTINGS_PATH, {}) or {}
    out = dict(SETTINGS_DEFAULTS)
    for s in SETTINGS_SCHEMA:
        if s["key"] in raw:
            try:
                out[s["key"]] = clean_setting(s, raw[s["key"]])
            except ValueError:
                pass
    for k, v in raw.items():  # 모르는 키(예: ecos_api_key)도 그대로
        out.setdefault(k, v)
    return out


def clean_setting(s, v):
    t = s["type"]
    if t == "bool":
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on")
        return bool(v)
    if t in ("int", "float"):
        x = float(v)
        if x != x:
            raise ValueError("숫자가 아니에요")
        x = max(s.get("min", x), min(s.get("max", x), x))
        return int(round(x)) if t == "int" else round(x, 3)
    if t == "times":
        items = v if isinstance(v, list) else re.split(r"[,\s]+", str(v))
        out = []
        for it in items:
            m = re.match(r"^(\d{1,2}):?(\d{2})$", str(it).strip())
            if not m:
                continue
            h, mi = int(m.group(1)), int(m.group(2))
            if 0 <= h < 24 and 0 <= mi < 60:
                out.append("%02d:%02d" % (h, mi))
        out = sorted(set(out))
        if not out:
            raise ValueError("시각을 하나 이상 적어 주세요 (예: 08:00, 16:30)")
        return out[:8]
    if t == "select":
        if v not in s["options"]:
            raise ValueError("고를 수 없는 값이에요")
        return v
    if t == "tabs":
        d = dict(s["default"])
        if isinstance(v, dict):
            for k in d:
                if k in v:
                    d[k] = bool(v[k])
        return d
    return v


def update_slots():
    """자동 수집 시각 [(시, 분), ...]"""
    return [tuple(int(x) for x in t.split(":")) for t in settings()["update_times"]]
