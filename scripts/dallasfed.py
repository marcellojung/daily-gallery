"""댈러스 연은 공개 자료 (키 없음, 엑셀 파일) — 경제지표 화면(scripts/econ.py)에서 씀

- wei          주간 경제지수(WEI): 소매·실업수당·전력 등 10가지로 매주 내는 미국 성장률 (목요일)
- igrea        세계 실물경기 지수(Kilian): 벌크선 운임으로 본 원자재 수요, 추세 대비 % (매월)
- tmos         텍사스 제조업 설문의 전반적 경기 지수, 계절조정 (매월 마지막 월요일쯤)
- pce_trim     절사평균 PCE 물가, 1년 전 대비 % (매월)
- shale        셰일 업체가 새 유정을 팔 때 필요한 WTI 유가, 모든 응답 평균 (해마다 1분기)
- house_kr     한국 실질 집값 지수 (국제 주택가격 DB, 분기, 석 달쯤 늦음)
"""
import html
import io
import re
import subprocess
import zipfile
from datetime import date, datetime, timedelta

import osdep
from kis import CURL

UA = "DailyGallery/1.0 (personal desktop app)"
BASE = "https://www.dallasfed.org/"
SINCE = "1999"  # 이때부터 (1년 전 대비를 2000년부터 그릴 수 있게)


def get(url, timeout=40):
    """(HTTP 코드, 바이트). 앱 이름을 그대로 밝힌다"""
    r = subprocess.run([CURL, "-sSL", *osdep.GZ, "--max-time", str(timeout), "-A", UA, "-w", "\n%{http_code}", url], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("curl 실패(%s): %s" % (r.returncode, r.stderr.decode("utf-8", "ignore").strip()[:120]))
    body, _, code = r.stdout.rpartition(b"\n")
    return int(code or 0), body


def _sheet(data, name):
    """엑셀(xlsx) 한 시트 → [{열: 글자}] (표준 라이브러리만)"""
    if data[:2] != b"PK":
        raise RuntimeError("엑셀 파일이 아님")
    z = zipfile.ZipFile(io.BytesIO(data))
    txt = lambda s: html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", s, re.S)))  # noqa: E731
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        ss = [txt(s) for s in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S)]
    rel = {re.search(r'Id="([^"]+)"', r).group(1): re.search(r'Target="([^"]+)"', r).group(1)
           for r in re.findall(r"<Relationship [^>]+>", z.read("xl/_rels/workbook.xml.rels").decode("utf-8"))}
    for s in re.findall(r"<sheet [^>]+>", z.read("xl/workbook.xml").decode("utf-8")):
        if name and html.unescape(re.search(r'name="([^"]*)"', s).group(1)) != name:
            continue
        t = rel[re.search(r'r:id="([^"]+)"', s).group(1)]
        x, out = z.read(t[1:] if t.startswith("/") else "xl/" + t).decode("utf-8"), []
        for r in re.findall(r"<row [^>]*?>(.*?)</row>", x, re.S):
            d = {}
            for m in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
                v = re.search(r"<v>(.*?)</v>", m.group(3) or "", re.S)
                if v:
                    d[m.group(1)] = ss[int(v.group(1))] if 't="s"' in m.group(2) else v.group(1)
            if d:
                out.append(d)
        return out
    raise RuntimeError("시트 '%s' 없음" % name)


def _load(path, sheet):
    code, body = get(BASE + path)
    if code != 200:
        raise RuntimeError("HTTP %d" % code)
    return _sheet(body, sheet)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _xday(v):
    n = _f(v)
    return date(1899, 12, 30) + timedelta(days=int(n)) if n and n > 1000 else None


def _need(rows, n):
    rows = [(t, round(v, 2)) for t, v in rows if v is not None and t >= SINCE]
    if len(rows) < n:
        raise RuntimeError("댈러스 연은 파일 모양이 바뀜")
    return rows


def wei():
    out = []
    for r in _load("research/-/media/documents/research/wei/weekly-economic-index.xlsx", "2008-current"):
        m = re.match(r"(\d\d)/(\d\d)/(\d{4})$", r.get("A") or "")
        d = "%s-%s-%s" % (m.group(3), m.group(1), m.group(2)) if m else str(_xday(r.get("A")) or "")
        if d:
            out.append((d, _f(r.get("B"))))
    return _need(out, 50)


def igrea():
    rows = _load("-/media/Documents/research/igrea/igrea.xlsx", "Kilian Index")
    return _need([(_xday(r.get("A")).strftime("%Y%m"), _f(r.get("B"))) for r in rows if _xday(r.get("A"))], 50)


def tmos():
    rows = _load("~/media/Documents/research/surveys/tmos/documents/index_sa.xls", None)
    k = next((c for c, v in rows[0].items() if v == "bact"), None)
    out = []
    for r in rows[1:]:
        try:
            t = datetime.strptime(r.get("A") or "", "%b-%y").strftime("%Y%m")
        except ValueError:
            continue
        out.append((t, _f(r.get(k))))
    return _need(out, 50)


def pce_trim():
    rows = _load("~/media/documents/research/pce/pcehist", "Web - Historical")
    return _need([(_xday(r.get("A")).strftime("%Y%m"), _f(r.get("D"))) for r in rows if _xday(r.get("A"))], 50)


def shale():
    rows = _load("-/media/documents/research/surveys/des/documents/breakeven.xlsx", "New Wells")
    head = next((r for r in rows if r.get("A") == "Play"), {})
    al = next((r for r in rows if (r.get("A") or "").strip() == "All Responses"), {})
    return _need([(v[:4], _f(al.get(c))) for c, v in head.items() if re.match(r"\d{4}:Q\d$", v)], 3)


def house_kr(last="", today=None):
    """last보다 새 분기 파일만 찾는다. 새것이 없으면 빈 목록"""
    d = today or date.today()
    q = d.year * 4 + (d.month - 1) // 3
    for k in range(1, 5):
        y, n = divmod(q - k, 4)
        t = "%dQ%d" % (y, n + 1)
        if last and t <= last:
            return []
        code, body = get(BASE + "~/media/documents/research/international/houseprice/hp%02d%02d.xlsx" % (y % 100, n + 1))
        if code == 200 and body[:2] == b"PK":
            rows = _sheet(body, "RHPI")
            c = next((c for r in rows[:3] for c, v in r.items() if "Korea" in v), None)
            return _need([(r["A"].replace(":", ""), _f(r.get(c))) for r in rows if re.match(r"\d{4}:Q\d$", r.get("A") or "")], 20)
    raise RuntimeError("국제 주택가격 파일을 찾지 못함")


if __name__ == "__main__":
    for f in (wei, igrea, tmos, pce_trim, shale, house_kr):
        try:
            print(f.__name__, f()[-3:])
        except Exception as e:  # noqa: BLE001
            print(f.__name__, "실패:", e)
