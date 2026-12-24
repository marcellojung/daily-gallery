"""연은의 예측 자료 (키 없음) — 경제지표 화면(scripts/econ.py)에서 씀

- inflation  클리블랜드 연은 Inflation Nowcasting: 아직 발표되지 않은 달의 CPI·PCE 상승률(1년 전 대비 %) 예측. 평일마다 갱신
- gdpnow     애틀랜타 연은 GDPNow: 이번 분기 미국 성장률(전 분기 대비 연율 %) 예측. 한 주에 여러 번 갱신

둘 다 비상업·개인 이용은 출처를 적으면 된다(두 연은의 Terms of Use). 받은 값을 다시 배포하지 않는다.
"""
import json
import re
from datetime import datetime

from dallasfed import _f, _sheet, _xday, get

CLE = "https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_year.json"
ATL = "https://www.atlantafed.org/research-and-data/data/gdpnow"
ATL_XLSX = "https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/gdpnow/GDPTrackingModelDataAndForecasts.xlsx"
SERIES = {"CPI Inflation": "now_cpi", "Core CPI Inflation": "now_core", "PCE Inflation": "now_pce", "Core PCE Inflation": "now_pce_core"}
ACTUAL = {"Actual PCE Inflation": "pce", "Actual Core PCE Inflation": "pce_core"}  # 처음 발표된 값(2013년부터) — 댈러스 연은 표에 없는 옛날 달만 채운다


def _ok(url, timeout=40):
    code, body = get(url, timeout)
    if code != 200:
        raise RuntimeError("HTTP %d" % code)
    return body


def parse_inflation(charts, names=SERIES):
    """달마다 차트 하나, 그 안에 날마다의 예측 → 달마다 마지막 예측"""
    out, at = {s: [] for s in names.values()}, ""
    for ch in charts:
        m = re.match(r"(\d{4})-(\d{1,2})$", str((ch.get("chart") or {}).get("subcaption") or ""))
        if not m:
            continue
        at = str(ch["chart"].get("_comment") or "")[:10] or at
        for d in ch.get("dataset") or []:
            v = [_f(p.get("value")) for p in d.get("data") or []]
            v = [x for x in v if x is not None]
            if d.get("seriesname") in names and v:
                out[names[d["seriesname"]]].append(("%s%02d" % (m.group(1), int(m.group(2))), round(v[-1], 2)))
    if any(len(r) < 12 for r in out.values()):
        raise RuntimeError("클리블랜드 연은 파일 모양이 바뀜")
    out["_now_at"] = at
    return out


def inflation():
    return parse_inflation(json.loads(_ok(CLE).decode("utf-8-sig")))


def pce_actual():
    out = parse_inflation(json.loads(_ok(CLE).decode("utf-8-sig")), ACTUAL)
    out.pop("_now_at")
    return out


def parse_gdpnow(page):
    """(분기, 예측, 갱신한 날)"""
    v = re.search(r'class="data-value">\s*([-−–]?\s*[\d.]+)\s*%', page)
    q = re.search(r"GDPNow Estimate for (\d{4}):\s*Q([1-4])", page)
    d = re.search(r"Updated:\s*(?:</strong>)?\s*([A-Z][a-z]+ \d{1,2}, \d{4})", page)
    if not v or not q:
        raise RuntimeError("GDPNow 페이지 모양이 바뀜")
    return "%sQ%s" % q.groups(), float(re.sub(r"[−–]", "-", v.group(1)).replace(" ", "")), datetime.strptime(d.group(1), "%B %d, %Y").strftime("%Y-%m-%d") if d else ""


def parse_track(rows):
    """엑셀 TrackRecord: 분기마다 발표 직전 예측과 실제 첫 발표값"""
    now, act = [], []
    for r in rows[1:]:
        d = _xday(r.get("A"))
        if d and _f(r.get("B")) is not None:
            t = "%dQ%d" % (d.year, (d.month + 2) // 3)
            now.append((t, round(_f(r["B"]), 2)))
            if _f(r.get("C")) is not None:
                act.append((t, round(_f(r["C"]), 2)))
    if len(act) < 12:
        raise RuntimeError("GDPNow 엑셀 모양이 바뀜")
    return sorted(now), sorted(act)


def gdpnow(last_actual=""):
    """last_actual: 저장해 둔 실제값의 마지막 분기. 지난 분기 것이 이미 있으면 큰 엑셀(11MB)은 받지 않는다."""
    q, v, at = parse_gdpnow(_ok(ATL).decode("utf-8", "ignore"))
    n = int(q[:4]) * 4 + int(q[5]) - 2
    out = {"gdpnow": [(q, v)], "_gdpnow_at": at}
    if (last_actual or "") < "%dQ%d" % (n // 4, n % 4 + 1):
        now, act = parse_track(_sheet(_ok(ATL_XLSX, 120), "TrackRecord"))
        out.update(gdpnow=[x for x in now if x[0] < q] + [(q, v)], gdp_adv=act)
    return out


if __name__ == "__main__":
    for f in (inflation, gdpnow):
        try:
            print(f.__name__, {k: v if isinstance(v, str) else v[-3:] for k, v in f().items()})
        except Exception as e:  # noqa: BLE001
            print(f.__name__, "실패:", e)
