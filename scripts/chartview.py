"""일봉 하나로 차트를 읽는 계산 (지수·종목 공용, 인터넷·DB를 쓰지 않는다).

read(rows) → {관점: {"v": 1 롱 / 0 중립 / -1 숏 / None 자료 부족, "fact": 지금 모습, "level": 판단이 바뀌는 가격, "target": 목표 가격}}
rows = [{"d","o","h","l","c","v"}…] 오래된 것부터, 마지막이 판단하는 날. 뒷날 자료는 절대 보지 않는다.

- 이동평균과 일목구름은 tradesig.py(자동매매와 같은 식)를 그대로 쓴다.
- 고점·저점은 '보통 하루 움직임(ATR)의 몇 배를 되돌렸나'로 정한다. 그래서 지수처럼 얌전한 것과 종목처럼 출렁이는 것에 같은 잣대를 쓸 수 있다.
"""
import math

from tradesig import cloud, sma

NEED = 150      # 필요한 일봉 수 (120일선 기울기, 일목구름)
BOX = 60        # 박스로 볼 거래일 수
TURN = 1.6      # 고점·저점으로 인정할 되돌림 (ATR의 배수)
FAR = 1.5       # 20일선에서 하루 움직임의 이 배수만큼 벌어지면 쫓지 않고 되돌림을 본다
STRETCH = 1.3   # 닷새 움직임이 보통 폭의 이 배수를 넘으면 과한 것으로 본다
FRESH = 25      # 모양이 이 거래일보다 오래되면 보지 않는다


def atr(rows, n=20):
    tr = [max(b["h"], a["c"]) - min(b["l"], a["c"]) for a, b in zip(rows[-n - 1:-1], rows[-n:])]
    return sum(tr) / len(tr)


def swings(rows, turn=TURN):
    """번갈아 나오는 고점·저점 [(자리, 값, 1 고점 / -1 저점)…]. 맨 끝 것은 아직 바뀔 수 있다"""
    out, step, up = [], atr(rows, min(60, len(rows) - 1)) * turn, None
    hi = lo = 0
    for i, r in enumerate(rows):
        if up is None:
            hi, lo = i if r["h"] > rows[hi]["h"] else hi, i if r["l"] < rows[lo]["l"] else lo
            if r["h"] - rows[lo]["l"] >= step and lo < i:
                out, up, hi = [(lo, rows[lo]["l"], -1)], True, i
            elif rows[hi]["h"] - r["l"] >= step and hi < i:
                out, up, lo = [(hi, rows[hi]["h"], 1)], False, i
        elif up:
            if r["h"] >= rows[hi]["h"]:
                hi = i
            elif rows[hi]["h"] - r["l"] >= step:
                out.append((hi, rows[hi]["h"], 1))
                up, lo = False, i
        else:
            if r["l"] <= rows[lo]["l"]:
                lo = i
            elif r["h"] - rows[lo]["l"] >= step:
                out.append((lo, rows[lo]["l"], -1))
                up, hi = True, i
    if up is not None:
        out.append((hi, rows[hi]["h"], 1) if up else (lo, rows[lo]["l"], -1))
    return out


def _flip(rows, side):
    """side=-1이면 위아래를 뒤집은 봉. 고점 모양을 저점 모양과 같은 코드로 찾는다"""
    return rows if side > 0 else [dict(r, o=-r["o"], h=-r["l"], l=-r["h"], c=-r["c"]) for r in rows]


def shoulders(rows, side):
    """역헤드앤숄더(side=1)·헤드앤숄더(side=-1). 왼어깨·머리·오른어깨가 다 나온 것 가운데 가장 반듯한 것.
    머리에서 바닥을 두 번 다지는 일이 흔해서, 이웃한 저점끼리만 보지 않고 저점 셋을 골라 본다.
    {"neck": 넥라인, "low": 오른어깨, "head", "tall", "target", "done": 넥라인을 넘었나, "age": 오른어깨 뒤 거래일}"""
    r, n, best = _flip(rows, side), len(rows), None
    lows, px, day = [(i, p) for i, p, k in swings(r) if k < 0][-10:], r[-1]["c"], atr(r)
    for y, (d, ld) in enumerate(lows):
        if n - 1 - d > FRESH or px < ld + .7 * day or min(x["c"] for x in r[d:]) < ld:  # 오른어깨에서 돌아섰고, 그 뒤로 깨지 않았나
            continue
        for x, (a, la) in enumerate(lows[:max(0, y - 1)]):
            b = min(range(a + 1, d), key=lambda i: r[i]["l"])
            head = r[b]["l"]
            if not head < min(la, ld) or d - a < 10 or d - a > 120 or not 1 / 3.5 <= (b - a) / max(1, d - b) <= 3.5:
                continue
            i1, i2 = max(range(a, b + 1), key=lambda i: r[i]["h"]), max(range(b, d + 1), key=lambda i: r[i]["h"])
            h1, h2 = r[i1]["h"], r[i2]["h"]
            neck = (h1 + h2) / 2
            tall = neck - head
            # 어깨는 머리보다 뚜렷이 얕고(높이의 20~80%), 두 어깨가 비슷하고, 두 봉우리가 크게 기울지 않게
            if not (.2 <= (la - head) / tall <= .8 and .2 <= (ld - head) / tall <= .8 and abs(la - ld) / tall <= .4 and abs(h1 - h2) / tall <= .5) or tall < 4 * day:
                continue
            if px > neck + tall / 2:  # 완성 뒤 목표의 절반을 갔으면 다 쓴 모양
                continue
            skew = abs(la - ld) / tall + abs(h1 - h2) / tall + .3 * abs(math.log((b - a) / max(1, d - b)))  # 좌우가 얼마나 다른가
            if not best or skew < best["skew"]:
                best = {"skew": skew, "neck": neck * side, "low": ld * side, "head": head * side, "tall": tall, "target": (neck + tall) * side, "done": px > neck, "age": n - 1 - d,
                        "pts": [(i, p * side) for i, p in ((a, la), (i1, h1), (b, head), (i2, h2), (d, ld))]}
    return best


def double(rows, side):
    """쌍바닥(1)·쌍봉(-1): 비슷한 자리의 저점 둘과 그 사이 뚜렷한 반등. 둘째 저점에서 하루 움직임만큼은 돌아서야 한다"""
    r, n, best = _flip(rows, side), len(rows), None
    lows, px, day = [(i, p) for i, p, k in swings(r) if k < 0][-8:], r[-1]["c"], atr(r)
    for y, (d, ld) in enumerate(lows):
        if n - 1 - d > FRESH or px < ld + day or min(x["c"] for x in r[d:]) < ld:
            continue
        for a, la in lows[:y]:
            low = min(la, ld)
            if not 5 <= d - a <= 80 or min(x["l"] for x in r[a:d + 1]) < low - .3 * day:
                continue
            top = max(range(a, d + 1), key=lambda i: r[i]["h"])
            neck = r[top]["h"]
            tall = neck - low
            if px > neck + tall / 2:
                continue
            if px <= neck and (n - 1 - d > 10 or px > low + .5 * tall):  # 아직 완성 전이면 둘째 저점 가까이에 있을 때만
                continue
            if tall >= 3 * day and abs(la - ld) <= min(.25 * tall, 1.5 * day) and (not best or tall > best["tall"]):
                best = {"neck": neck * side, "low": low * side, "tall": tall, "target": (neck + tall) * side, "done": px > neck, "age": n - 1 - d,
                        "pts": [(i, p * side) for i, p in ((a, la), (top, neck), (d, ld))]}
    return best


def _pct(a, b):
    return (a / b - 1) * 100


def read(rows, num=None):
    """관점별 판단. num은 가격을 글로 바꾸는 함수"""
    f = num or (lambda x: "{:,.0f}".format(x) if abs(x) >= 1000 else "{:,.2f}".format(x))
    if len(rows) < NEED:
        return {}
    c, last, out = [r["c"] for r in rows], rows[-1], {}
    m20, m120, px, day = sma(c, 20), sma(c, 120), c[-1], atr(rows)

    # 이평선은 위냐 아래냐보다 '얼마나 떨어져 있나'로 본다 (거리 = 하루 움직임 ATR의 몇 배)
    # 20일선: 딛고 있으면 롱, 바로 아래에 걸리면 숏. 위로 너무 멀면 쫓지 않고, 아래로 너무 멀면 되돌림을 본다
    m, up = m20[-1], m20[-1] > m20[-6]
    d = (px - m) / day
    v = -1 if d >= FAR else 1 if d <= -FAR else 1 if 0 <= d <= 1 and up else -1 if -1 <= d < 0 and not up else 0
    out["ma20"] = {"v": v, "d": round(d, 2), "level": m, "fact": "20일선(%s)보다 %.1f%% %s%s, 선은 %s" % (
        f(m), abs(_pct(px, m)), "위" if d >= 0 else "아래", "로 많이 벌어짐" if abs(d) >= FAR else "", "오르는 중" if up else "내리는 중")}

    # 120일선: 위에서 내려와 닿으면 받침(매수 자리), 바로 아래면 천장, 한참 아래면 되돌림의 목표일 뿐(중립), 아주 멀리 위면 결국 밟으러 내려온다고 본다
    m = m120[-1]
    d = (px - m) / day
    v = 1 if 0 <= d <= 1.5 else -1 if -1.5 <= d < 0 or d > 3.8 else 0
    out["ma120"] = {"v": v, "d": round(d, 2), "level": m, "fact": "120일선(%s)보다 %.1f%% %s, %s" % (
        f(m), abs(_pct(px, m)), "위" if d >= 0 else "아래", "딛고 있음" if 0 <= d <= 1.5 else "받침까지 멂" if d > 3.8 else "받침 위" if d > 0 else "못 올라탐" if d >= -1.5 else "되돌림 목표로 남음")}

    # 일목구름: 아래에서 안으로 들어오거나 위에서 상단을 딛으면 롱(들어왔으면 목표는 구름 상단), 아래로 빠지면 숏
    now, was = cloud(rows), cloud(rows, -6)
    if now and was:
        lo, hi = now
        old = 1 if c[-6] > was[1] else -1 if c[-6] < was[0] else 0
        if px > hi:
            v, word = (1, "상단을 딛고 있음") if px - hi <= 1.5 * day else (0, "위로 떨어져 있음")
        elif px < lo:
            v, word = (-1, "막 빠져나옴") if old >= 0 else (0, "하단에 막혀 있음" if lo - px <= 2 * day else "아래로 떨어져 있음")
        else:
            v, word = (1, "아래에서 막 들어옴") if old < 0 else (-1, "위에서 내려옴") if old > 0 else (0, "안에서 움직임")
        out["cloud"] = {"v": v, "level": hi if px > hi else lo, "lo": lo, "hi": hi, "fact": "구름(%s~%s) %s" % (f(lo), f(hi), word)}

    # 헤드앤숄더 / 쌍바닥·쌍봉: 위아래 모양이 다 있으면 더 큰 것
    for key, find, good, bad in (("hs", shoulders, "역헤드앤숄더", "헤드앤숄더"), ("double", double, "쌍바닥", "쌍봉")):
        a, b = find(rows, 1), find(rows, -1)
        g, s = (a, 1) if a and (not b or a["tall"] >= b["tall"]) else (b, -1)
        if not g:
            out[key] = {"v": 0, "fact": "뚜렷한 모양 없음"}
            continue
        stop = g["low"]
        out[key] = {"v": s, "level": stop, "target": g["target"], "neck": g["neck"], "done": g["done"], "pts": g["pts"], "fact": "%s %s. 넥라인 %s, %s %s" % (
            good if s > 0 else bad, "완성" if g["done"] else "만드는 중", f(g["neck"]), "오른어깨" if key == "hs" else "바닥" if s > 0 else "천장", f(stop))}

    # 박스 위치
    w = rows[-BOX:]
    hi, lo = max(r["h"] for r in w), min(r["l"] for r in w)
    at = (px - lo) / (hi - lo) * 100 if hi > lo else 50
    out["box"] = {"v": 1 if at <= 45 else -1 if at >= 75 else 0, "at": round(at), "level": lo if at <= 50 else hi, "lo": lo, "hi": hi, "fact": "60일 박스(%s~%s)의 %d%% 자리" % (f(lo), f(hi), at)}

    # 종가 자리: 하루 안에서 어디서 끝났나 + 그날 방향
    span = last["h"] - last["l"]
    at, mv = (px - last["l"]) / span * 100 if span else 50, (px - c[-2]) / day
    v = 1 if at >= 65 and mv > .3 else -1 if at <= 35 and mv < -.3 else 0
    out["close"] = {"v": v, "level": last["l"] if v >= 0 else last["h"], "fact": "%+.1f%%, 하루 움직임의 %s에서 마감" % (_pct(px, c[-2]), "위쪽" if at >= 65 else "아래쪽" if at <= 35 else "가운데")}

    # 과한 움직임: 닷새 동안 보통보다 훨씬 많이 갔으면 되돌림 쪽으로 본다
    z = (px - c[-6]) / (atr(rows[:-5]) * 5 ** .5)
    out["irregular"] = {"v": -1 if z >= STRETCH else 1 if z <= -STRETCH else 0, "z": round(z, 2), "fact": "닷새 동안 %+.1f%%, 보통 폭의 %.1f배" % (_pct(px, c[-6]), abs(z))}

    # 거래량: 평소보다 뚜렷이 많을 때만
    vs = [r.get("v") or 0 for r in rows[-21:]]
    if all(vs):
        x = vs[-1] / (sum(vs[:-1]) / 20)
        out["volume"] = {"v": 0 if x < 1.4 or abs(px - c[-2]) < .3 * day else 1 if px > c[-2] else -1, "x": round(x, 2), "fact": "20일 평균의 %.1f배" % x}
    else:
        out["volume"] = {"v": None, "fact": "거래량 자료 없음"}
    return out


def levels(rows, r):
    """지금 가격 위아래에서 의미 있는 가격 [(이름, 값)…]: 이평선, 구름, 박스, 모양의 넥라인·어깨"""
    out = [("20일선", r["ma20"]["level"]), ("120일선", r["ma120"]["level"]), ("60일 저점", r["box"]["lo"]), ("60일 고점", r["box"]["hi"])]
    if r.get("cloud"):
        out += [("구름 하단", r["cloud"]["lo"]), ("구름 상단", r["cloud"]["hi"])]
    for k in ("hs", "double"):
        if r[k].get("neck"):
            out += [("넥라인", r[k]["neck"]), (("오른어깨" if k == "hs" else "바닥" if r[k]["v"] > 0 else "천장"), r[k]["level"])]
    return out
