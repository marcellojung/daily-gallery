"""CNN 공포·탐욕지수 (미국 증시 심리, 0 = 극단적 공포 ~ 100 = 극단적 탐욕)

CNN 화면이 쓰는 주소에서 몇 시간에 한 번만 받는다. 공식 API가 아니라서 언제든 막히거나 모양이 바뀔 수 있다.
앱 이름을 그대로 밝히고 요청하고, CNN이 거절하면 브라우저인 척하지 않고 하루 쉰다. 받은 값은 이 맥에서 혼자 볼 때만 쓴다.
"""
import json
from datetime import datetime, timezone

import dallasfed

URL = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
PARTS = [("market_momentum_sp500", "주가 흐름", "S&P500이 125일 평균보다 위인지"), ("stock_price_strength", "신고가", "52주 신고가 종목이 신저가보다 많은지"),
         ("stock_price_breadth", "거래 폭", "오르는 종목에 거래가 몰리는지"), ("put_call_options", "풋·콜 옵션", "하락에 거는 옵션이 많은지"),
         ("market_volatility_vix", "변동성", "VIX가 50일 평균보다 낮은지"), ("junk_bond_demand", "하이일드 채권", "위험한 채권에도 돈이 가는지"),
         ("safe_haven_demand", "안전자산 선호", "국채보다 주식 수익이 좋은지")]


class Refused(RuntimeError):
    """CNN이 앱의 요청을 거절함"""


def word(v):
    return ("bad", "극단적 공포") if v < 25 else ("warn", "공포") if v < 45 else ("mid", "중립") if v <= 55 else ("good", "탐욕") if v <= 75 else ("warn", "극단적 탐욕 (과열)")


def parse(text):
    d = json.loads(text)
    rows = {}
    for p in d["fear_and_greed_historical"]["data"]:
        if p.get("y") is not None:
            rows[datetime.fromtimestamp(p["x"] / 1000, timezone.utc).strftime("%Y-%m-%d")] = round(float(p["y"]), 1)
    parts = [{"n": n, "h": h, "v": round(float(d[k]["score"])), "s": word(float(d[k]["score"]))} for k, n, h in PARTS if (d.get(k) or {}).get("score") is not None]
    if len(rows) < 2:
        raise RuntimeError("CNN 자료 모양이 바뀜")
    return sorted(rows.items()), parts


def fetch(since=""):
    """since(YYYY-MM-DD)를 주면 그날부터, 없으면 최근 1년"""
    code, body = dallasfed.get(URL + ("/" + since if since else ""), 30)
    if code in (401, 403, 418, 429, 451):
        raise Refused("CNN이 요청을 거절함(HTTP %d)" % code)
    if code != 200:
        raise RuntimeError("CNN HTTP %d" % code)
    return parse(body.decode("utf-8", "ignore"))
