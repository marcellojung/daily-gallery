"""요약에서 종목 이름 찾기 — invest/mentions.js와 같은 규칙 (아침 브리핑·MCP에서 씀)

규칙을 바꿀 때는 두 파일을 함께 고친다. 자주 쓰는 다른 이름(ALIAS)은 mentions.js 한 곳에만 적고 여기서는 읽어 온다.
시험: python3 scripts/test_mentions.py (같은 자료로 자바스크립트 쪽 결과와 견준다)
"""
import json
import os
import re

from common import ROOT

JS = os.path.join(ROOT, "invest", "mentions.js")
CH = "0-9a-z가-힣一-龥"
JOSA = "은|는|이|가|을|를|의|에|와|과|도|로|만|에서|에게|부터|까지|보다|이나|나|랑|하고|주가|주"
_drop = re.compile("[^" + CH + "]+")
_alias = None


def aliases():
    global _alias
    if _alias is None:
        try:
            with open(JS, encoding="utf-8") as f:
                body = re.search(r"var ALIAS = (\{.*?\n  \});", f.read(), re.S).group(1)
            _alias = json.loads(re.sub(r"(?<=[{,\s])([A-Z]+)(?=\s*:)", r'"\1"', body))
        except (OSError, AttributeError, ValueError):
            _alias = {}
    return _alias


def norm(s):
    return _drop.sub("", str(s or "").lower())


def keys(sym, name):
    """종목 → (태그와 견줄 말들, 문장에서 찾을 규칙 또는 None)"""
    base = re.sub(r"\([^)]*\)", " ", str(name or "")).strip()
    al = aliases()
    words = ([base] if base and (base != sym or len(base) > 3) else []) + (al.get(sym) or al.get(str(sym)[:6]) or [])
    tags, text = set(), []
    for w in words:
        k = norm(w)
        if not k:
            continue
        tags.add(k)
        if len(k) > 2 or w != base:  # 두 글자 이름(기아·메타)은 문장에서는 다른 뜻일 수 있어 태그로만
            text.append(r"\s*".join(re.escape(p.lower()) for p in w.split()))
    return tags, re.compile("(^|[^%s])(%s)(?=$|[^%s]|(%s)($|[^%s]))" % (CH, "|".join(text), CH, JOSA, CH)) if text else None


def tag_hit(tag, k):
    w = [x for x in _drop.split(str(tag or "").lower()) if x]
    return any("".join(w[i:j]) in k[0] for i in range(len(w)) for j in range(i + 1, len(w) + 1))


def text_hit(s, k):
    return bool(k[1] and k[1].search(str(s or "").lower()))


def find(videos, sym, name):
    """그 종목이 나온 요약 [(영상, 이름이 든 투자 아이디어들)]"""
    k, out = keys(sym, name), []
    for v in videos:
        if v.get("status") == "pending":
            continue
        ideas = [t for t in v.get("ideas") or [] if text_hit(t, k)]
        if ideas or any(tag_hit(t, k) for t in v.get("tags") or []) or text_hit(v.get("title"), k) or text_hit(v.get("one_liner"), k):
            out.append((v, ideas))
    return out
