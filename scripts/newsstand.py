"""뉴스 스탠드: 하루 한 번 만드는 신문 (뉴스 탭)

- 1면·면별 기사: Google 뉴스 한국판 RSS. 정치 기사는 빼고 AI · 경제 · 증시·투자 · 테크 · 세계 경제 · SNS 화제 위주.
  1면은 이 면들 기사 가운데 여러 매체가 함께 다룬(같은 소식 기사가 많은) 순서로. 키 없음.
- 오늘의 화제: Google 트렌드 한국 '지금 뜨는 검색어' RSS(검색량 + 관련 기사·사진). 키 없음.
  쓰레드·X 인기글은 무료 공식 API가 없어서(X는 유료, 쓰레드 공개글 검색은 Meta 앱 심사 필요) 이걸로 대신한다.

만든 호는 data/newsstand/YYYY-MM-DD.js(화면이 불러 씀)로 저장하고, 목록은 data/newsstand-index.js.
화면은 newsstand/newsstand.js · newsstand.css.
하루 한 번: 관리 탭 '발행 시각'(기본 06시)이 지나면 그날 호를 만든다 —
  맥 launchd(30분마다 깨는 update.py --source schedule)가 만들고, 앱에서 탭을 열었는데 없으면 그때 만든다.

    python3 scripts/newsstand.py            # 오늘 호가 없으면 만들기
    python3 scripts/newsstand.py --force    # 오늘 호를 다시 만들기
"""
import html
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from common import DATA_DIR, KST, now_kst  # noqa: E402

ED_DIR = os.path.join(DATA_DIR, "newsstand")
INDEX_JS = os.path.join(DATA_DIR, "newsstand-index.js")
LOCK = os.path.join(DATA_DIR, "newsstand.lock")
LOG = os.path.join(DATA_DIR, "newsstand.log")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
GN = "https://news.google.com/rss"
GN_TAIL = "hl=ko&gl=KR&ceid=KR:ko"
SECTIONS = [  # [키, 면 이름, Google 뉴스 토픽(없으면 검색만), 검색어(토픽이 없거나 막힐 때)]
    ["ai", "AI", None, "AI OR 인공지능 OR 생성형 OR 챗GPT OR 오픈AI OR LLM OR 에이전트"],
    ["biz", "경제", "BUSINESS", "경제 OR 산업 OR 기업 OR 금리 OR 부동산"],
    ["mkt", "증시·투자", None, "증시 OR 코스피 OR 나스닥 OR 주가 OR 투자 OR 환율 OR 비트코인"],
    ["tech", "테크", "TECHNOLOGY", "반도체 OR 스마트폰 OR 빅테크 OR 스타트업 OR IT"],
    ["gbiz", "세계 경제", None, "연준 OR 월가 OR 미국 경제 OR 중국 경제 OR 글로벌 기업 OR 관세"],
    ["sns", "SNS 화제", None, "누리꾼 OR SNS OR 온라인 커뮤니티 OR 화제 OR 밈 OR 스레드 OR 틱톡 OR 인스타그램 OR 숏폼"]]
# 정치 기사는 싣지 않음: 제목(또는 화제 검색어)에 이런 말이 있으면 뺀다
POLITICS = re.compile(r"국회|대통령|대통령실|청와대|여당|야당|여야|민주당|국민의힘|국힘|조국혁신당|개혁신당|진보당|정의당|의원|정당|당대표|원내대표|"
                      r"최고위|선거|총선|대선|지선|경선|공천|탄핵|특검|국정|청문회|정치|정권|내각|총리|장관|차관|비서실장|대변인|대표회담|"
                      r"윤석열|이재명|한동훈|김건희|조국|이준석|우원식|오세훈|홍준표|김동연|진중권|천대엽|국정감사|국감|계엄|헌재|헌법재판소|"
                      r"대법원장|법관|사법부|검찰|북한|김정은|외교부|통일부|국방|안보|군사|모병제|징병|정상회담|상원|하원|의회|시위")


def political(*texts):
    return any(POLITICS.search(t or "") for t in texts)
TRENDS = "https://trends.google.com/trending/rss?geo=KR"
FORMAT = 4  # 호 형식. 지면 구성을 바꾸면 올림 → 화면이 예전 형식의 오늘 호를 보면 다시 만든다


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_kst().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def curl(url, timeout=15):
    r = subprocess.run(["/usr/bin/curl", "-sSL", "--compressed", "--max-time", str(timeout), "-A", UA,
                        "-H", "Accept-Language: ko-KR,ko;q=0.9", "-w", "\n%{http_code}", url], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:140]))
    body, _, code = r.stdout.decode("utf-8", "ignore").rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError("HTTP %s" % code)
    return body


TR_CACHE = os.path.join(DATA_DIR, "translate-cache.json")
TR_URL = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=ko&dt=t&q="
_HANGUL = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def foreign(text):
    """한글이 하나도 없고 글자가 3개 이상이면 외국어로 봄 (예: 'premier league', 베트남어·태국어 화제)"""
    text = text or ""
    return not _HANGUL.search(text) and len(_LETTER.findall(text)) >= 3


class Translator:
    """외국어 제목을 한국어로 (Google 번역 무료 주소, 키 없음). 한 번 번역한 문장은 data/translate-cache.json에 보관.
    실패하면 원문 그대로 둔다 — 신문 만들기가 번역 때문에 멈추지 않게."""

    def __init__(self, errors):
        self.errors, self.failed, self.n = errors, 0, 0
        try:
            with open(TR_CACHE, encoding="utf-8") as f:
                self.cache = json.load(f)
        except (OSError, ValueError):
            self.cache = {}

    def __call__(self, text):
        text = (text or "").strip()
        if not text or not foreign(text):
            return None
        if text in self.cache:
            return self.cache[text] if self.cache[text] != text else None
        if self.failed >= 3:  # 계속 실패하면 이번 호는 번역 포기
            return None
        try:
            data = json.loads(curl(TR_URL + quote(text[:400]), timeout=8))
            ko = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
        except Exception as e:  # noqa: BLE001
            self.failed += 1
            if self.failed == 3:
                self.errors.append("번역: %s" % str(e)[:80])
            return None
        if not ko:
            return None
        self.cache[text] = ko  # 번역해도 같은 말(예: HBM4)도 적어 두어 다시 묻지 않음
        self.n += 1
        return ko if ko != text else None

    def item(self, x, key="title"):
        """x[key]가 외국어면 번역해 바꾸고 원문은 x[key + '_orig']에"""
        ko = self(x.get(key))
        if ko:
            x[key + "_orig"], x[key] = x[key], ko
        return x

    def save(self):
        if not self.n:
            return
        keep = dict(list(self.cache.items())[-3000:])
        tmp = TR_CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False)
        os.replace(tmp, TR_CACHE)


def _t(s):
    try:
        return parsedate_to_datetime(s or "").astimezone(KST).isoformat(timespec="minutes")
    except (TypeError, ValueError, IndexError):
        return None


def _key(title):
    return re.sub(r"\W+", "", title or "")[:36]


def _related(desc):
    """Google 뉴스 항목 설명의 <ol><li><a>제목</a> <font>매체</font></li>… → 같은 사건의 다른 기사들"""
    out = []
    for m in re.finditer(r'<a href="([^"]+)"[^>]*>(.*?)</a>(?:&nbsp;|\s)*<font[^>]*>(.*?)</font>', desc or "", re.S):
        out.append({"url": html.unescape(m.group(1)), "title": html.unescape(re.sub("<[^>]+>", "", m.group(2))).strip(),
                    "source": html.unescape(re.sub("<[^>]+>", "", m.group(3))).strip()})
    return out


def google_news(path, limit):
    root = ET.fromstring(curl(GN + path + ("&" if "?" in path else "?") + GN_TAIL))
    out = []
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None and src_el.text else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        if not title:
            continue
        if political(title):
            continue
        rel = [r for r in _related(it.findtext("description")) if _key(r["title"]) != _key(title) and not political(r["title"])][:4]
        out.append({"title": title, "source": source, "url": (it.findtext("link") or "").strip(), "t": _t(it.findtext("pubDate")), "related": rel})
        if len(out) >= limit:
            break
    return out


def google_trends(limit=20):
    root = ET.fromstring(curl(TRENDS))
    out = []
    for it in root.iter("item"):
        g = lambda el, n: (el.findtext("{*}" + n) or "").strip()  # noqa: E731
        news = []
        for n in it.findall("{*}news_item"):
            news.append({"title": html.unescape(g(n, "news_item_title")), "url": g(n, "news_item_url"),
                         "source": html.unescape(g(n, "news_item_source")), "picture": g(n, "news_item_picture")})
        term = html.unescape((it.findtext("title") or "").strip())
        npol = sum(1 for n in news if political(n["title"]))
        if political(term) or (news and npol * 2 >= len(news)):  # 정치 화제는 뺌 (관련 기사 절반 이상이 정치)
            continue
        news = [n for n in news if not political(n["title"])]
        out.append({"term": term, "traffic": g(it, "approx_traffic"),
                    "t": _t(it.findtext("pubDate")), "picture": g(it, "picture"), "picture_source": g(it, "picture_source"),
                    "news": [n for n in news if n["title"] and n["url"]]})
        if len(out) >= limit:
            break
    return out


def issue_times():
    """관리 탭 '발행 시각' (예: ["06:00", "18:00"]), 정렬"""
    t = common.settings().get("newsstand_times") or ["06:00"]
    return sorted(t)


def edition_day(now=None):
    """지금 보여 줄 호의 날짜: 첫 발행 시각 전이면 어제 호"""
    now = now or now_kst()
    return (now if now.strftime("%H:%M") >= issue_times()[0] else now - timedelta(days=1)).strftime("%Y-%m-%d")


def last_slot(now=None):
    """지금까지 지난 가장 최근 발행 시각(datetime). 첫 시각 전이면 어제 마지막 시각"""
    now = now or now_kst()
    ts = issue_times()
    today = [t for t in ts if t <= now.strftime("%H:%M")]
    if today:
        h, m = today[-1].split(":")
        return now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    h, m = ts[-1].split(":")
    return (now - timedelta(days=1)).replace(hour=int(h), minute=int(m), second=0, microsecond=0)


def _read(day):
    try:
        s = open(os.path.join(ED_DIR, day + ".js"), encoding="utf-8").read()
        return json.loads(s[s.index("(") + 1:s.rindex(")")])
    except (OSError, ValueError):
        return None


def editions():
    if not os.path.isdir(ED_DIR):
        return []
    return sorted(f[:-3] for f in os.listdir(ED_DIR) if re.match(r"^\d{4}-\d{2}-\d{2}\.js$", f))


def write_index():
    eds = editions()
    idx = {"dates": eds, "latest": eds[-1] if eds else None, "written_at": now_kst().isoformat(timespec="seconds"),
           "times": issue_times()}
    tmp = INDEX_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.NEWSSTAND_INDEX = %s;\n" % json.dumps(idx, ensure_ascii=False))
    os.replace(tmp, INDEX_JS)
    return idx


def prune(keep_days):
    cut = (now_kst() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    for d in editions():
        if d < cut:
            try:
                os.remove(os.path.join(ED_DIR, d + ".js"))
            except OSError:
                pass


def build(day=None):
    """그날 호를 만들어 저장. 반환: 호(dict)"""
    started = time.time()
    day = day or edition_day()
    errors, front, sections, trends, pool = [], [], [], [], {}
    for i, (key, name, topic, q) in enumerate(SECTIONS):
        if i:
            time.sleep(0.8)  # 한꺼번에 부르면 429를 받기 쉬움
        try:
            got = None
            if topic:
                try:
                    got = google_news("/headlines/section/topic/" + topic, 20)
                except Exception:  # noqa: BLE001  토픽 피드가 막히면 검색 피드로
                    time.sleep(0.8)
            if got is None:
                got = google_news("/search?q=" + quote(q + " when:1d"), 20)
            pool[key] = got
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (name, str(e)[:100]))
            pool[key] = []
    # 1면: SNS 화제를 뺀 면들 기사 가운데 여러 매체가 다룬(같은 소식 기사가 많은) 것부터, 같으면 최신
    cand, seen = [], set()
    for key, name, _t, _q in SECTIONS:
        if key == "sns":
            continue
        for rank, x in enumerate(pool.get(key) or []):
            k = _key(x["title"])
            if k not in seen:
                seen.add(k)
                cand.append((len(x.get("related") or []), -rank, x.get("t") or "", dict(x, sec=name)))
    cand.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
    front = [c[3] for c in cand[:17]]
    ai = [dict(x, sec="AI") for x in (pool.get("ai") or [])[:1]]
    if ai and _key(ai[0]["title"]) not in set(_key(x["title"]) for x in front[:5]):  # AI 머리기사는 1면 위쪽에
        front = [x for x in front if _key(x["title"]) != _key(ai[0]["title"])]
        front.insert(1, ai[0])
        front = front[:17]
    seen = set(_key(x["title"]) for x in front)
    for key, name, _t, _q in SECTIONS:
        items = [x for x in (pool.get(key) or []) if _key(x["title"]) not in seen][:9]
        seen.update(_key(x["title"]) for x in items)
        sections.append({"key": key, "name": name, "items": items})
    try:
        trends = google_trends(20)
    except Exception as e:  # noqa: BLE001
        errors.append("오늘의 화제: %s" % str(e)[:100])
    # 외국어 제목·화제는 한국어로 옮김 (원문은 *_orig). 화제의 관련 기사는 한국어 기사를 앞으로
    tr = Translator(errors)
    for x in front + [i for s in sections for i in s["items"]]:
        tr.item(x)
        for r in x.get("related") or []:
            tr.item(r)
    for t in trends:
        t["news"].sort(key=lambda n: 0 if _HANGUL.search(n["title"]) else 1)
        tr.item(t, "term")
        for n in t["news"][:3]:
            tr.item(n)
    tr.save()
    if not front and not any(s["items"] for s in sections) and not trends:
        raise RuntimeError("기사를 하나도 받지 못했어요 · " + "; ".join(errors[:3]))
    eds = editions()
    no = len([d for d in eds if d < day]) + 1
    prev = _read(day) if day in eds else None
    pan = ((prev or {}).get("pan") or 1) + 1 if prev else 1  # 같은 날 다시 찍으면 2판, 3판…
    ed = {"v": FORMAT, "date": day, "no": no, "pan": pan, "built_at": now_kst().isoformat(timespec="seconds"), "front": front, "sections": sections,
          "trends": trends, "errors": errors, "took": round(time.time() - started, 1),
          "sources": {"news": "Google 뉴스 (한국)", "trends": "Google 트렌드 · 지금 뜨는 검색어 (한국)"}}
    os.makedirs(ED_DIR, exist_ok=True)
    path = os.path.join(ED_DIR, day + ".js")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write("window.__newsstand && window.__newsstand(%s);\n" % json.dumps(ed, ensure_ascii=False))
    os.replace(path + ".tmp", path)
    prune(common.settings().get("newsstand_keep_days", 120))
    write_index()
    log("%s호(%s) 1면 %d · 면 %d · 화제 %d · %.1f초%s" % (no, day, len(front), sum(len(s["items"]) for s in sections), len(trends),
                                                time.time() - started, (" · 오류 " + "; ".join(errors)) if errors else ""))
    return ed


def ensure_today(force=False):
    """오늘 호가 없으면(또는 force) 만든다. 반환: {ok, built, date, message}"""
    import fcntl
    day = edition_day()
    have = os.path.exists(os.path.join(ED_DIR, day + ".js"))
    if have and not force:  # 이미 있어도 그 뒤 발행 시각이 지났으면 새로 찍음(예: 18:00 판)
        old = _read(day) or {}
        try:
            stale = old.get("built_at", "") < last_slot().isoformat(timespec="seconds") or (old.get("v") or 1) < FORMAT
        except Exception:  # noqa: BLE001
            stale = False
        have = not stale
    if have and not force:
        if not os.path.exists(INDEX_JS):
            write_index()
        return {"ok": True, "built": False, "date": day, "message": "%s 호가 이미 있어요" % day}
    os.makedirs(DATA_DIR, exist_ok=True)
    lk = open(LOCK, "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return {"ok": False, "built": False, "date": day, "error": "다른 곳에서 신문을 만드는 중이에요. 잠시 뒤 다시 열어 주세요."}
    try:
        old = _read(day) or {}
        if not force and old and old.get("built_at", "") >= last_slot().isoformat(timespec="seconds") and (old.get("v") or 1) >= FORMAT:
            return {"ok": True, "built": False, "date": day, "message": "%s 호가 이미 있어요" % day}  # 기다리는 사이 다른 쪽이 만들었음
        ed = build(day)
        return {"ok": True, "built": True, "date": day, "no": ed["no"], "errors": ed["errors"],
                "message": "%s 제%d호 %d판을 만들었어요 (%.0f초)" % (day, ed["no"], ed["pan"], ed["took"])}
    except Exception as e:  # noqa: BLE001
        log("실패: %s" % e)
        return {"ok": False, "built": False, "date": day, "error": str(e)[:200]}
    finally:
        lk.close()


def status():
    eds = editions()
    last = _read(eds[-1]) if eds else None
    return {"count": len(eds), "first": eds[0] if eds else None, "latest": eds[-1] if eds else None, "today": edition_day(),
            "latest_built": (last or {}).get("built_at"), "latest_pan": (last or {}).get("pan"), "times": issue_times(),
            "size": sum(os.path.getsize(os.path.join(ED_DIR, d + ".js")) for d in eds)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = ensure_today(force="--force" in argv)
    print(r.get("message") or r.get("error"))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
