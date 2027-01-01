"""가격 알림을 텔레그램으로도 보내는 곳 (Python 3.9, 표준 라이브러리만). 보내기만 하고, 텔레그램에서 온 말로 무엇을 하지는 않는다.

연결: ① @BotFather에서 만든 내 봇의 토큰을 화면에 붙여 넣는다 → ② 봇 주소(t.me/봇?start=번호)를 열어 '시작'을 누른다
     → ③ 그 번호를 보낸 대화를 찾아 '알림 받을 곳'으로 기억한다. 번호를 모르는 사람은 봇에 말을 걸어도 연결되지 않는다.
저장: data/telegram.json (나만 읽기, git에 안 올라감). 토큰은 화면·기록·명령줄에 다시 내보내지 않는다.
"""
import json
import os
import re
import secrets
import subprocess

import osdep
from common import DATA_DIR, load_json

API = "https://api.telegram.org"
PATH = os.path.join(DATA_DIR, "telegram.json")  # {token, bot, code} → 연결되면 {token, bot, chat, who, error}
TOKEN_RE = re.compile(r"^\d{5,16}:[A-Za-z0-9_-]{30,80}$")


class TelegramError(ValueError):
    pass


def _load():
    v = load_json(PATH, {})
    return v if isinstance(v, dict) else {}


def _save(v):
    tmp = PATH + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_WRONLY, 0o600), "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    os.replace(tmp, PATH)


def _call(token, method, **body):
    """토큰이 든 주소는 프로그램 목록(ps)에 보이지 않게 curl의 표준입력으로 넘긴다"""
    q = lambda s: '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')  # noqa: E731
    conf = "url = %s\nheader = \"Content-Type: application/json\"\ndata-binary = %s\n" % (q("%s/bot%s/%s" % (API, token, method)), q(json.dumps(body)))
    try:
        r = subprocess.run([osdep.CURL, "-sS", "--max-time", "10", "-K", "-"], input=conf.encode(), capture_output=True, timeout=20)
        res = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        res = None
    if not isinstance(res, dict):
        raise TelegramError("텔레그램에 연결하지 못했어요. 인터넷을 확인해 주세요")
    if res.get("ok"):
        return res.get("result")
    code = res.get("error_code")
    raise TelegramError({401: "봇 토큰이 맞지 않아요. BotFather에서 받은 토큰을 다시 붙여 넣어 주세요", 404: "봇 토큰이 맞지 않아요. BotFather에서 받은 토큰을 다시 붙여 넣어 주세요",
                         403: "텔레그램에서 봇이 차단되어 있어요. 봇 대화를 열어 차단을 풀어 주세요",
                         409: "이 봇을 다른 프로그램이 쓰고 있어요. BotFather에서 새 봇을 만들어 연결해 주세요",
                         429: "텔레그램이 잠시 쉬라고 해요. 조금 뒤에 다시 할게요"}.get(code) or "텔레그램 오류 %s: %s" % (code, str(res.get("description") or "")[:120]))


def on():
    return bool(_load().get("chat"))


def view():
    """화면에 보일 것. 토큰은 넣지 않는다"""
    c = _load()
    if not c.get("token"):
        return {"step": "off"}
    if not c.get("chat"):
        return {"step": "link", "bot": c["bot"], "code": c["code"]}
    return {"step": "on", "bot": c["bot"], "who": c.get("who") or "", "error": c.get("error") or ""}


def set_token(token):
    token = str(token or "").strip()
    if not TOKEN_RE.match(token):
        raise TelegramError("토큰 모양이 아니에요. 123456789:ABC… 처럼 생긴 줄을 통째로 붙여 넣어 주세요")
    bot = str((_call(token, "getMe") or {}).get("username") or "")
    if not re.match(r"^\w{3,64}$", bot, re.A):
        raise TelegramError("봇 이름을 읽지 못했어요")
    _save({"token": token, "bot": bot, "code": secrets.token_hex(6)})


def link():
    """'시작'을 누른 대화를 찾아 알림 받을 곳으로 기억한다"""
    c = _load()
    if not c.get("token") or c.get("chat"):
        return
    for u in _call(c["token"], "getUpdates", limit=100, timeout=0, allowed_updates=["message"]) or []:
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") == "private" and str(m.get("text") or "").split()[-1:] == [c["code"]]:
            who = " ".join(str(chat.get(k) or "") for k in ("first_name", "last_name")).strip()[:60]
            _call(c["token"], "sendMessage", chat_id=chat["id"], text="데일리 갤러리와 연결됐어요. 정해 둔 가격에 닿으면 여기로 알려 드릴게요.")
            _save({"token": c["token"], "bot": c["bot"], "chat": chat["id"], "who": who})
            return
    raise TelegramError("아직 '시작'을 누른 기록이 없어요. 봇 대화를 열어 시작을 누른 뒤 다시 확인해 주세요")


def off():
    try:
        os.remove(PATH)
    except FileNotFoundError:
        pass


def send(text):
    """보내지 못하면 TelegramError. 까닭은 화면에서 볼 수 있게 적어 둔다"""
    c, bad = _load(), ""
    if not c.get("chat"):
        raise TelegramError("텔레그램이 연결되지 않았어요")
    try:
        _call(c["token"], "sendMessage", chat_id=c["chat"], text=text[:4000])
    except TelegramError as e:
        bad = str(e)
        raise
    finally:
        if bad != (c.get("error") or ""):
            _save(dict(c, error=bad))
