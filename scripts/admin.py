#!/usr/bin/env python3
"""관리 탭: 상태 모아 보기 · 설정 저장 · 로그 · 바로 실행 (Python 3.9, 표준 라이브러리만).

  python3 scripts/admin.py                 # 상태 요약을 터미널에
  python3 scripts/admin.py --json < 요청    # 앱(관리 탭)이 부르는 길
      {"op": "status"}
      {"op": "save", "values": {"market_period_sec": 60, ...}}
      {"op": "logs", "name": "fetch.log", "lines": 200}
      {"op": "run", "what": "market" | "kis-check" | "names" | "newsstand"}
      {"op": "phone"}  폰에서 누른 것이 왔는지 지금 확인 (폰 앱을 연결한 맥에서만)
      {"op": "newsstand", "force": false}  뉴스 스탠드 오늘 호가 없으면 만들기 (뉴스 스탠드 탭이 부름)
설정 항목은 common.SETTINGS_SCHEMA에 있고, 값은 settings.json에 저장한다(모르는 키는 그대로 둠).
화면에서 바로 쓰는 몇 가지(탭 보이기, 첫 화면, 시세 주기)는 data/settings.js로도 옮겨 적는다.
"""
import contextlib
import glob
import io
import json
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import osdep  # noqa: E402
import common  # noqa: E402
from common import DATA_DIR, INFOGRAPHIC_DIR, KST, QUEUE_DIR, ROOT, SUMMARY_DIR, load_json, now_kst, save_json  # noqa: E402

SETTINGS_JS = os.path.join(DATA_DIR, "settings.js")
LAUNCH_AGENT = os.path.expanduser("~/Library/LaunchAgents/local.dailygallery.update.plist")
LOGS = ["app-update.log", "schedule.log", "fetch.log", "market.log", "newsstand.log", "realestate.log"]


def _which(name):
    return osdep.tool(name)


def _age(path):
    try:
        return int(time.time() - os.path.getmtime(path))
    except OSError:
        return None


def _iso(ts):
    return datetime.fromtimestamp(ts, KST).isoformat(timespec="seconds") if ts else None


def write_settings_js(cfg=None):
    cfg = cfg or common.settings()
    pub = {k: cfg[k] for k in ("tabs", "start_tab", "market_period_sec", "market_background", "theme")}
    tmp = SETTINGS_JS + ".tmp"
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.SETTINGS = %s;\n" % json.dumps(pub, ensure_ascii=False))
    os.replace(tmp, SETTINGS_JS)


def next_runs(times, n=3):
    now = now_kst()
    out = []
    for d in range(3):
        day = (now + timedelta(days=d)).replace(second=0, microsecond=0)
        for t in times:
            h, m = (int(x) for x in t.split(":"))
            at = day.replace(hour=h, minute=m)
            if at > now:
                out.append(at.isoformat(timespec="minutes"))
    return sorted(out)[:n]


def launchd_info():
    """앱이 등록한 자동 실행(맥 launchd, 윈도우 작업 스케줄러)이 있는지, 몇 시로 등록됐는지"""
    if osdep.WIN:
        return osdep.task_info()
    if not os.path.exists(LAUNCH_AGENT):
        return {"registered": False, "times": []}
    try:
        with open(LAUNCH_AGENT, "rb") as f:
            pl = plistlib.load(f)
        ci = pl.get("StartCalendarInterval") or []
        if isinstance(ci, dict):
            ci = [ci]
        return {"registered": True, "times": sorted("%02d:%02d" % (c.get("Hour", 0), c.get("Minute", 0)) for c in ci)}
    except Exception:  # noqa: BLE001
        return {"registered": True, "times": []}


def db_stats():
    path = os.path.join(DATA_DIR, "gallery.db")
    out = {"size": os.path.getsize(path) if os.path.exists(path) else 0}
    if not out["size"]:
        return out
    try:
        con = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=2)
        cur = con.cursor()
        cols = [r[1] for r in cur.execute("PRAGMA table_info(videos)")]
        out["videos"] = cur.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        out["watched"] = cur.execute("SELECT COUNT(*) FROM videos WHERE watched=1").fetchone()[0] if "watched" in cols else None
        out["liked"] = cur.execute("SELECT COUNT(*) FROM videos WHERE liked=1").fetchone()[0] if "liked" in cols else None
        if "date" in cols:
            out["first"], out["last"] = cur.execute("SELECT MIN(date), MAX(date) FROM videos WHERE date != ''").fetchone()
        if "kind" in cols:
            out["blogs"] = cur.execute("SELECT COUNT(*) FROM videos WHERE kind='blog'").fetchone()[0]
        for t in ("notes", "infographics"):
            try:
                out[t] = cur.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
            except sqlite3.Error:
                pass
        con.close()
    except sqlite3.Error as e:
        out["error"] = str(e)[:120]
    return out


def market_db_stats():
    """data/market.db (선물 미결제약정 기록)"""
    path = os.path.join(DATA_DIR, "market.db")
    out = {"size": os.path.getsize(path) if os.path.exists(path) else 0}
    if not out["size"]:
        return out
    try:
        con = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=2)
        cur = con.cursor()
        try:
            out["kr_rows"], out["kr_days"], out["kr_first"], out["kr_last"] = cur.execute(
                "SELECT COUNT(*), COUNT(DISTINCT date), MIN(date), MAX(date) FROM kr_oi").fetchone()
        except sqlite3.Error:
            pass
        try:
            out["cot_rows"], out["cot_prods"], out["cot_first"], out["cot_last"] = cur.execute(
                "SELECT COUNT(*), COUNT(DISTINCT prod), MIN(date), MAX(date) FROM cot").fetchone()
        except sqlite3.Error:
            pass
        try:
            out["news_rows"], out["news_first"], out["news_last"] = cur.execute("SELECT COUNT(*), MIN(t), MAX(t) FROM news").fetchone()
        except sqlite3.Error:
            pass
        try:
            out["bars"], out["bars_syms"], out["bars_first"], out["bars_last"] = cur.execute(
                "SELECT COUNT(*), COUNT(DISTINCT sym), MIN(d), MAX(d) FROM bars").fetchone()
        except sqlite3.Error:
            pass
        try:
            out["re_trade"], out["re_regions"], out["re_first"], out["re_last"] = cur.execute(
                "SELECT COUNT(*), COUNT(DISTINCT lawd), MIN(ymd), MAX(ymd) FROM re_trade").fetchone()
            out["re_rent"] = cur.execute("SELECT COUNT(*) FROM re_rent").fetchone()[0]
        except sqlite3.Error:
            pass
        try:
            meta = dict(cur.execute("SELECT k, v FROM meta").fetchall())
            out["kr_at"] = _iso(float(meta["kr_at"])) if meta.get("kr_at") else None
            out["cot_at"] = _iso(float(meta["cot_at"])) if meta.get("cot_at") else None
            out["cot_error"] = meta.get("cot_error") or ""
        except (sqlite3.Error, ValueError):
            pass
        con.close()
    except sqlite3.Error as e:
        out["error"] = str(e)[:120]
    return out


def newsstand_status():
    try:
        import newsstand
        return newsstand.status()
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def dir_size(path):
    total = 0
    for dp, _, fs in os.walk(path):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total


def running():
    r = load_json(os.path.join(DATA_DIR, "running.json"), None)
    if not r or not r.get("pid"):
        return None
    try:
        return r if osdep.alive(r["pid"]) else None
    except (OSError, ValueError):
        return None


def market_status():
    m = load_json(os.path.join(DATA_DIR, "market-cache.json"), None) or {}
    k = m.get("kis") or {}
    tok = load_json(os.path.join(DATA_DIR, "kis-token.json"), {}) or {}
    quotes = m.get("quotes") or {}
    src = {}
    for q in quotes.values():
        src[q.get("src") or "yahoo"] = src.get(q.get("src") or "yahoo", 0) + 1
    names = load_json(os.path.join(DATA_DIR, "market-names.json"), None) or {}
    ys = load_json(os.path.join(DATA_DIR, "yahoo-state.json"), {}) or {}
    return {
        "updated_at": m.get("updated_at"), "took": m.get("took"), "count": len(quotes), "by_source": src,
        "stale": sum(1 for q in quotes.values() if q.get("stale")), "errors": m.get("errors") or {},
        "kis": {"key": bool(k.get("on")), "off": bool(k.get("off")), "from": k.get("from"), "count": k.get("count"),
                "calls": k.get("calls"), "error": k.get("error"), "errors": len(k.get("errors") or {}),
                "token_exp": _iso(tok.get("exp")), "kis_env": os.path.exists(os.path.join(ROOT, "kis.env"))},
        "yahoo": {"pause_until": _iso(ys.get("pause_until")) if (ys.get("pause_until") or 0) > time.time() else None,
                  "last_at": _iso(ys.get("at")), "last_error": ys.get("last_error")},
        "crypto": (m.get("crypto") or {}).get("count"),
        "news": len(m.get("news") or []), "news_at": _iso(m.get("news_at")),
        "names": {"count": len(names.get("rows") or []), "at": _iso(names.get("_at"))},
        "log_tail": _tail(os.path.join(DATA_DIR, "market.log"), 1),
    }


def _tail(path, n):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 64 * 1024))
            lines = f.read().decode("utf-8", "ignore").splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return ""


def status():
    cfg = common.settings()
    write_settings_js(cfg)
    last = load_json(os.path.join(DATA_DIR, "last_update.json"), {}) or {}
    fs = load_json(os.path.join(DATA_DIR, "fetch_status.json"), {}) or {}
    cs = load_json(os.path.join(DATA_DIR, "channel_state.json"), {}) or {}
    chans = []
    for c in fs.get("channels", []):
        st = cs.get(c.get("name"), {})
        chans.append({"name": c.get("name"), "kind": c.get("kind") or ("blog" if c.get("blog_id") else "youtube"), "ok": c.get("ok"),
                      "new": c.get("new"), "error": c.get("error") or st.get("last_error") or "", "last_ok_at": st.get("last_ok_at"),
                      "fails": st.get("fails", 0)})
    infos = sorted(f[:-5] for f in os.listdir(INFOGRAPHIC_DIR) if f.endswith(".html")) if os.path.isdir(INFOGRAPHIC_DIR) else []
    try:
        import build
        archives = [{k: a.get(k) for k in ("name", "blog_id", "total", "fetched", "digested", "since", "note_built_at", "listing_done")}
                    for a in build.collect_archives()]
    except Exception as e:  # noqa: BLE001
        archives = [{"error": str(e)[:120]}]
    logs = []
    for name in LOGS:
        p = os.path.join(DATA_DIR, name)
        if os.path.exists(p):
            logs.append({"name": name, "size": os.path.getsize(p), "at": _iso(os.path.getmtime(p))})
    return {
        "now": now_kst().isoformat(timespec="seconds"),
        "settings": cfg, "schema": common.SETTINGS_SCHEMA,
        "update": {"last": last, "next": next_runs(cfg["update_times"]) if cfg["auto_update"] else [], "running": running(),
                   "queue": len(glob.glob(os.path.join(QUEUE_DIR, "*.json"))),
                   "summaries": len(glob.glob(os.path.join(SUMMARY_DIR, "*", "*.md"))), "channels": chans,
                   "launchd": launchd_info()},
        "tools": {"claude": _which("claude"), "yt_dlp": _which("yt-dlp"), "deno": _which("deno")},
        "infographics": {"count": len(infos), "latest": infos[-1] if infos else None, "age": _age(os.path.join(INFOGRAPHIC_DIR, infos[-1] + ".html")) if infos else None},
        "archives": archives, "market": market_status(), "db": db_stats(), "mdb": market_db_stats(), "newsstand": newsstand_status(),
        "storage": {"data": dir_size(DATA_DIR), "youtube": dir_size(os.path.join(ROOT, "youtube")), "archive": dir_size(os.path.join(ROOT, "archive"))},
        "logs": logs,
    }


def save(values):
    cur = load_json(common.SETTINGS_PATH, {}) or {}
    before = common.settings()
    errors = {}
    for s in common.SETTINGS_SCHEMA:
        if s["key"] not in values:
            continue
        try:
            cur[s["key"]] = common.clean_setting(s, values[s["key"]])
        except (ValueError, TypeError) as e:
            errors[s["key"]] = str(e) or "값을 확인해 주세요"
    if errors:
        return {"ok": False, "error": "저장하지 못한 항목이 있어요", "field_errors": errors}
    save_json(common.SETTINGS_PATH, cur)
    after = common.settings()
    write_settings_js(after)
    changed = [s["key"] for s in common.SETTINGS_SCHEMA if before.get(s["key"]) != after.get(s["key"])]
    return {"ok": True, "changed": changed,
            "schedule_changed": any(k in changed for k in ("auto_update", "update_times")),
            "status": status()}


def logs(name, lines=200):
    if name not in LOGS:
        return {"ok": False, "error": "볼 수 없는 로그예요"}
    lines = max(20, min(int(lines or 200), 2000))
    return {"ok": True, "name": name, "text": _tail(os.path.join(DATA_DIR, name), lines)}


def run(what):
    import market
    buf = io.StringIO()
    t0 = time.time()
    if what == "market":
        res = market.handle({"op": "refresh", "force": True})
        d = res.get("data") or {}
        msg = "시세 %d종목 · %.1f초%s" % (len(d.get("quotes") or {}), d.get("took") or 0, " (방금 받은 값)" if res.get("cached") else "")
        return {"ok": bool(res.get("ok")), "message": msg, "error": res.get("error")}
    if what == "kis-check":
        market.apply_settings()
        with contextlib.redirect_stdout(buf):
            code = market.kis_check()
        return {"ok": code == 0, "message": "한투 점검 %.1f초" % (time.time() - t0), "output": buf.getvalue()[-12000:]}
    if what == "names":
        rows = market.build_names(force=True)
        return {"ok": True, "message": "이름 목록 %d개를 새로 만들었어요" % len(rows)}
    if what == "newsstand":
        import newsstand
        r = newsstand.ensure_today(force=True)
        return {"ok": r.get("ok"), "message": r.get("message"), "error": r.get("error")}
    return {"ok": False, "error": "알 수 없는 실행"}


MANUAL = os.path.join(ROOT, "docs", "manual.html")
MANUAL_NAME = "데일리 갤러리 사용설명서.html"


def manual(how):
    """사용설명서: save = 다운로드 폴더에 복사(같은 이름이면 새 내용으로 바꿈), open = 기본 브라우저로 열기"""
    if not os.path.exists(MANUAL):
        return {"ok": False, "error": "docs/manual.html이 없어요"}
    if how == "open":
        try:
            osdep.open_file(MANUAL)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": "열지 못했어요: %s" % e}
        return {"ok": True, "message": "기본 브라우저로 열었어요"}
    dest_dir = os.path.expanduser("~/Downloads")
    if not os.path.isdir(dest_dir):
        return {"ok": False, "error": "다운로드 폴더를 찾지 못했어요"}
    dest = os.path.join(dest_dir, MANUAL_NAME)
    try:
        shutil.copyfile(MANUAL, dest)
    except OSError as e:
        if osdep.WIN:
            return {"ok": False, "error": "다운로드 폴더에 쓰지 못했어요 (%s)" % e.strerror}
        return {"ok": False, "error": "다운로드 폴더에 쓰지 못했어요 (%s) — 맥 설정 › 개인정보 보호 › 파일 및 폴더에서 허용해 주세요" % e.strerror}
    try:
        osdep.reveal(dest)
    except Exception:  # noqa: BLE001  보여 주지 못해도 저장은 됐다
        pass
    return {"ok": True, "message": "다운로드 폴더에 저장했어요", "path": dest}


PHONE = os.path.join(ROOT, "mobile")
PHONE_AGENT = os.path.expanduser("~/Library/LaunchAgents/local.dailygallery.mobile.plist")


def phone_check():
    """폰에서 누른 것이 있으면 지금 받게 한다. 5분마다 도는 mobile/publish.py --tick을 한 번 당겨 시작만 하고 기다리지 않는다"""
    if osdep.WIN or not (os.path.exists(os.path.join(PHONE, ".token")) and os.path.exists(PHONE_AGENT)):
        return {"ok": True, "on": False}
    try:
        if time.time() - os.path.getmtime(os.path.join(PHONE, ".tick.json")) < 45:
            return {"ok": True, "on": True, "started": False}
    except OSError:
        pass
    env = dict(os.environ, PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")
    with open(os.path.join(PHONE, "publish.log"), "ab") as out:
        subprocess.Popen([sys.executable, os.path.join(PHONE, "publish.py"), "--tick"], cwd=ROOT, env=env,
                         stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    return {"ok": True, "on": True, "started": True}


def handle(req):
    op = req.get("op") or "status"
    if op == "status":
        return {"ok": True, "status": status()}
    if op == "save":
        return save(req.get("values") or {})
    if op == "subscriptions":
        import subscriptions
        return subscriptions.handle(req)
    if op == "logs":
        return logs(req.get("name"), req.get("lines"))
    if op == "manual":
        return manual(req.get("how") or "save")
    if op == "phone":  # 폰에서 누른 것이 왔는지 지금 확인 — 화면을 보고 있는 동안 index.html이 부름
        return phone_check()
    if op == "newsstand":
        import newsstand
        return newsstand.ensure_today(force=bool(req.get("force")))
    if op == "perf":  # 투자 탭 내 성과 — scripts/perf.py
        import perf
        return perf.handle(req)
    if op == "alert":  # 투자 탭 가격 알림 — scripts/pricealert.py
        import pricealert
        return pricealert.handle(req)
    if op == "intra":  # 투자 탭 신호 차트의 30분·1시간 봉 — scripts/intraday.py
        import intraday
        return intraday.handle(req)
    if op == "today":  # 신호 일봉 차트 끝에 흐리게 얹는 오늘 봉
        import intraday
        return intraday.today(req)
    if op == "lines":  # 투자 탭 신호 차트에 그은 선 — scripts/viewlines.py
        import viewlines
        return viewlines.handle(req)
    if op == "company":  # 투자 탭 종목 상세 실적·공시 — scripts/company.py
        import company
        return company.handle(req)
    if op == "flow":  # 투자 탭 종목 상세 외국인·기관 수급 — scripts/flow.py
        import flow
        return flow.handle(req)
    if op == "morning":  # 투자 탭 내 종목 브리핑 다시 만들기 — scripts/morning.py
        import morning
        return morning.handle(req)
    if op == "run":
        r = run(req.get("what"))
        r["status"] = status()
        return r
    return {"ok": False, "error": "알 수 없는 요청"}


def main(argv):
    if "--json" in argv:
        try:
            res = handle(json.loads(sys.stdin.read() or "{}"))
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "error": str(e)[:300]}
        sys.stdout.write(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=str))
        return 0
    st = status()
    u, m = st["update"], st["market"]
    print("지금 %s" % st["now"])
    print("수집: 마지막 %s (%s) · 다음 %s · 대기 %d · launchd %s" % (
        u["last"].get("ran_at"), u["last"].get("source"), ", ".join(u["next"]) or "자동 꺼짐", u["queue"], u["launchd"]))
    print("시세: %s · %s종목 %s · 한투 호출 %s · 오류 %d" % (m["updated_at"], m["count"], m["by_source"], m["kis"]["calls"], len(m["errors"])))
    print("인포그래픽: %s개, 최신 %s" % (st["infographics"]["count"], st["infographics"]["latest"]))
    print("설정:", {k: st["settings"][k] for k in ("auto_update", "update_times", "market_period_sec")})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
