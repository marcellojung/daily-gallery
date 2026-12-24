#!/usr/bin/env python3
"""전체 업데이트: 새 영상 수집(최근 24시간) → Claude Code 요약 → 갤러리 페이지 갱신.

앱의 '지금 업데이트' 버튼과 launchd 예약이 모두 이 스크립트를 실행한다.
  python3 scripts/update.py                   # 수동 실행 (항상 실행)
  python3 scripts/update.py --source schedule # 예약 실행: 08:00/16:30 이후 아직 안 돌았을 때만 실행
  python3 scripts/update.py --target retry    # 지난번 수집에 실패한 채널만 다시 수집 + 남은 요약 처리
  python3 scripts/update.py --target summarize # 새 영상 확인 없이 대기 중인 요약만 이어서
  python3 scripts/update.py --target rebuild  # 영상 확인 없이 파일 → DB → 페이지만 다시 만들기
                                              # (인포그래픽·데이터 표·아이디어 탭의 '다시 읽기' 버튼)
  python3 scripts/update.py --target subs     # 설명 기반 요약 전부 자막을 다시 받아 보고, 받은 것은 다시 요약
                                              # (유튜브 요약 탭의 '자막 다시 받기' 버튼)
"""
import argparse
import fcntl
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, KST, ensure_dirs, load_json, now_kst, save_json, settings, update_slots  # noqa: E402

LAST_PATH = os.path.join(DATA_DIR, "last_update.json")
RUNNING_PATH = os.path.join(DATA_DIR, "running.json")
# 자동 실행 시각·재시도·자막 재요약 등은 settings.json(관리 탭)에서 읽는다 — common.SETTINGS_SCHEMA 참고


def latest_slot(now):
    slots = update_slots()
    today = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in slots]
    past = [t for t in today if t <= now]
    if past:
        return past[-1]
    h, m = slots[-1]
    return (now - timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)


def auto_retry_due(now):
    """예약 실행 몫은 끝났지만 실패한 채널이 있으면 자동 재시도할 차례인지."""
    rec = load_json(LAST_PATH, {})
    if not rec.get("channel_errors"):
        return False
    slot = latest_slot(now).isoformat()
    ar = rec.get("auto_retry") or {}
    count = ar.get("count", 0) if ar.get("slot") == slot else 0
    if count >= settings()["auto_retry_max"]:
        return False
    try:
        last = datetime.fromisoformat(rec.get("ran_at", "")).astimezone(KST)
    except ValueError:
        return True
    return now - last >= timedelta(minutes=settings()["auto_retry_gap_min"])


PENDING_TRIES = 3  # 한 개도 못 한 채 끝난 '이어서 요약'은 자동 수집 시각마다 이만큼만


def pending_due(now):
    """지난 업데이트에서 다 못 한 요약이 남았으면 이어서 할 차례인지."""
    import summarize_local
    if not summarize_local.find_claude() or not summarize_local.pending_items():
        return False
    pt = load_json(LAST_PATH, {}).get("pending_try") or {}
    return pt.get("slot") != latest_slot(now).isoformat() or pt.get("count", 0) < PENDING_TRIES


def run_pending(now):
    """새 영상 확인 없이 대기 중인 요약만 이어서 처리한다."""
    import build
    import summarize_local
    print("대기 중인 요약 이어서 하는 중…", flush=True)
    summ = summarize_local.run()
    rec, slot = load_json(LAST_PATH, {}) or {}, latest_slot(now).isoformat()
    pt = rec.get("pending_try") or {}
    miss = (pt.get("count", 0) if pt.get("slot") == slot else 0) + (0 if summ["done"] else 1)
    rec.update(summarized=(rec.get("summarized") or 0) + summ["done"], pending=summ["pending"], failed=summ["failed"],
               claude_code=summ["claude"], pending_at=now.isoformat(timespec="seconds"), pending_try={"slot": slot, "count": miss})
    save_json(LAST_PATH, rec)
    build.main()
    print("이어서 요약 완료 · 요약 %d개%s" % (summ["done"], " · 대기 %d개" % summ["pending"] if summ["pending"] else ""), flush=True)
    return 0


def mark_running(source, target="youtube"):
    """앱이 '실행 중' 스피너를 보여줄 수 있게 실행 중 표시를 남긴다(예약 실행 포함)."""
    try:
        save_json(RUNNING_PATH, {"pid": os.getpid(), "source": source, "target": target,
                                 "started_at": now_kst().isoformat(timespec="seconds")})
    except OSError:
        pass


def clear_running():
    try:
        os.remove(RUNNING_PATH)
    except OSError:
        pass


def covered(now):
    last = load_json(LAST_PATH, {}).get("last_success_at")
    if not last:
        return False
    try:
        return datetime.fromisoformat(last).astimezone(KST) >= latest_slot(now)
    except ValueError:
        return False


UPGRADE_TRIES = 2    # '자막이 정말 없음'으로 확인되면 몇 번까지 다시 볼지 (429·네트워크 문제는 세지 않음)
TRIED_PATH = os.path.join(DATA_DIR, "transcript_tried.json")


def description_videos(days=None):
    """설명 기반으로 요약된 유튜브 영상 [(meta, path)] — 최신 것부터. days를 주면 그 기간 안만."""
    import glob
    import build
    from common import SUMMARY_DIR
    cutoff = (now_kst() - timedelta(days=days)).isoformat() if days else ""
    out = []
    for path in sorted(glob.glob(os.path.join(SUMMARY_DIR, "*", "*.md")), reverse=True):
        with open(path, encoding="utf-8", errors="ignore") as f:
            meta, _ = build.split_frontmatter(f.read())
        if meta.get("source") != "description":
            continue
        if cutoff and (meta.get("published") or "") < cutoff:
            continue
        meta.setdefault("id", os.path.basename(path)[:-3])
        if meta.get("kind") == "blog" or meta["id"].startswith("nb-"):  # 블로그 글엔 자막이 없음
            continue
        out.append((meta, path))
    return out


def queue_transcript_upgrades(fetch_youtube, force=False):
    """설명 기반으로 요약된 영상에 자막이 생겼으면 다시 요약하도록 queue에 넣는다.

    force=False(업데이트마다): 최근 transcript_upgrade_days일, 최대 transcript_upgrade_max개(settings.json), '자막 없음'이 UPGRADE_TRIES번 확인된 영상은 건너뜀.
    force=True('자막 다시 받기' 버튼): 기간·횟수 제한 없이 설명 기반 영상 전부.
    유튜브가 429로 막으면 그 자리에서 멈추고, 못 본 영상은 시도로 세지 않는다.
    돌려주는 값: {"added", "checked", "none", "limited", "left"}
    """
    from common import QUEUE_DIR, save_json as _save
    res = {"added": 0, "checked": 0, "none": 0, "limited": False, "left": 0}
    ytdlp = fetch_youtube.find_ytdlp()
    if not ytdlp:
        return res
    tried = load_json(TRIED_PATH, {}) or {}
    todo = []
    cfg = settings()
    for meta, _ in description_videos(None if force else cfg["transcript_upgrade_days"]):
        vid = meta["id"]
        if os.path.exists(os.path.join(QUEUE_DIR, vid + ".json")):
            continue
        if not force and tried.get(vid, 0) >= UPGRADE_TRIES:
            continue
        todo.append(meta)
    for i, meta in enumerate(todo):
        vid = meta["id"]
        if (not force and res["added"] >= cfg["transcript_upgrade_max"]) or fetch_youtube._rate_limited[0]:
            res["limited"] = res["limited"] or fetch_youtube._rate_limited[0]
            res["left"] = len(todo) - i
            break
        print("자막 확인 중: %s" % meta.get("title", vid), flush=True)
        transcript, lang = fetch_youtube.fetch_transcript(ytdlp, vid)
        status = fetch_youtube.last_status[0]
        res["checked"] += 1
        if not transcript:
            if status == "none":
                tried[vid] = tried.get(vid, 0) + 1
                res["none"] += 1
            elif status == "limited":
                res["limited"] = True
                res["left"] = len(todo) - i
                break
            continue
        tried.pop(vid, None)
        _save(os.path.join(QUEUE_DIR, vid + ".json"), {
            "id": vid, "channel": meta.get("channel", ""), "title": meta.get("title", ""),
            "url": meta.get("url") or "https://www.youtube.com/watch?v=" + vid,
            "published": meta.get("published", ""), "description": "",
            "transcript": transcript, "transcript_lang": lang,
            "queued_at": now_kst().isoformat(), "upgrade": True,
        })
        res["added"] += 1
    save_json(TRIED_PATH, tried)
    return res


def run_subs(args):
    """'자막 다시 받기': 설명 기반 요약 전부 자막을 다시 받아 보고, 받은 것은 자막 기준으로 다시 요약한다."""
    import fetch_youtube
    import summarize_local
    import build
    total = len(description_videos())
    print("자막 다시 받는 중… (설명 기반 요약 %d개)" % total, flush=True)
    res = queue_transcript_upgrades(fetch_youtube, force=True)
    summ = {"done": 0}
    if res["added"]:
        print("자막으로 다시 요약 중…", flush=True)
        summ = summarize_local.run()
    build.main()
    rec = load_json(LAST_PATH, {}) or {}
    rec["subs_retry"] = {"ran_at": now_kst().isoformat(timespec="seconds"), "total": total,
                         "upgraded": res["added"], "summarized": summ.get("done", 0),
                         "no_subs": res["none"], "limited": res["limited"], "left": res["left"],
                         "cookies": fetch_youtube.cookie_browser() if fetch_youtube.find_ytdlp() else ""}
    save_json(LAST_PATH, rec)
    build.main()  # 결과 반영
    if not fetch_youtube.find_ytdlp():
        msg = "자막 도구(yt-dlp)가 없어요 — 터미널에서 brew install yt-dlp"
    elif not total:
        msg = "설명 기반 요약이 없어요"
    else:
        msg = "자막 다시 받기 완료 · 자막으로 다시 요약 %d개" % res["added"]
        if res["none"]:
            msg += " · 자막 없는 영상 %d개" % res["none"]
        if res["limited"]:
            msg += " · 유튜브 요청 제한(429)으로 %d개 남음 — 잠시 뒤 다시 눌러 주세요" % res["left"]
    print(msg, flush=True)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="manual", choices=["manual", "app", "schedule"])
    ap.add_argument("--target", default="youtube", choices=["youtube", "retry", "rebuild", "subs", "summarize"],
                    help="youtube: 새 영상 확인·요약·페이지 갱신(기본) / retry: 실패한 채널만 다시 수집 / rebuild: 페이지·DB만 다시 만들기 / subs: 설명 기반 요약의 자막 다시 받기")
    args = ap.parse_args()
    ensure_dirs()

    lock = open(os.path.join(DATA_DIR, "update.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("이미 업데이트가 실행 중이에요.", flush=True)
        return 0

    now = now_kst()
    auto_retry = False
    if args.source == "schedule" and settings().get("newsstand_auto", True):
        try:  # 뉴스 스탠드: 발행 시각이 지났는데 오늘 호가 없으면 만든다 (launchd가 30분마다 깨움)
            import newsstand
            r = newsstand.ensure_today()
            if r.get("built") or not r.get("ok"):
                print("뉴스 스탠드: %s" % (r.get("message") or r.get("error")), flush=True)
        except Exception as exc:
            print("뉴스 스탠드 실패: %s" % exc, flush=True)
    if args.source == "schedule" and not settings()["auto_update"]:
        return 0  # 관리 탭에서 자동 수집을 껐음
    if args.source == "schedule" and covered(now):
        if not auto_retry_due(now):
            if not pending_due(now):
                return 0  # 이번 시각(08:00/16:30) 몫은 이미 처리됨
            args.target = "summarize"
        else:
            args.target, auto_retry = "retry", True  # 수집 실패한 채널이 있으면 30분 간격으로 최대 3번 자동 재시도
    args.auto_retry = auto_retry

    mark_running(args.source, args.target)
    try:
        if args.target == "rebuild":
            print("저장된 파일 다시 읽는 중…", flush=True)
            import build
            build.main()
            print("완료 · 페이지와 데이터 표를 다시 만들었어요", flush=True)
            return 0
        if args.target == "summarize":
            return run_pending(now)
        if args.target == "subs":
            return run_subs(args)
        return run(args, now)
    finally:
        clear_running()


def run(args, now):
    retry = args.target == "retry"
    print("실패한 채널 다시 수집 중…" if retry else "새 영상 확인 중…", flush=True)
    import fetch_youtube
    import summarize_local
    import build

    cfg = settings()
    if cfg["collect_youtube"]:
        fetch = fetch_youtube.main(["--no-build", "--lookback", str(cfg["lookback_hours"])] + (["--only-failed"] if retry else [])) or {}
    else:
        print("유튜브 수집 꺼짐(관리 탭)", flush=True)
        fetch = {"channels": [], "queued": []}
    fetched_ok = any(c.get("ok") for c in fetch.get("channels", [])) or not cfg["collect_youtube"]
    # 블로그(blogs.md) 새 글 확인 — 결과는 fetch_status.json에 합쳐진다
    try:
        import fetch_blogs
        if not cfg["collect_blogs"]:
            raise RuntimeError("블로그 수집 꺼짐(관리 탭)")
        fetch_blogs.LOOKBACK_HOURS = cfg["lookback_hours"]
        blog = fetch_blogs.main(["--only-failed"] if retry else [])
        fetched_ok = fetched_ok or any(c.get("ok") for c in blog.get("channels", []))
        fetch = dict(fetch, queued=list(fetch.get("queued", [])) + blog.get("queued", []))
    except Exception as exc:  # 블로그 쪽 문제로 유튜브 업데이트가 멈추지 않게
        print("블로그 확인 실패: %s" % exc, flush=True)
    status_now = load_json(os.path.join(DATA_DIR, "fetch_status.json"), {}) or {}
    fetch = dict(fetch, channels=status_now.get("channels", fetch.get("channels", [])))
    upgrades = queue_transcript_upgrades(fetch_youtube)["added"] if cfg["transcript_upgrade"] and cfg["collect_youtube"] else 0
    print("요약 중…", flush=True)
    summ = summarize_local.run()
    build.main()
    archives = []
    try:  # 지난 글 전체 보관·요약·인사이트 노트 (blogs.md에 '보관'이 적힌 블로그만, 한 번에 조금씩)
        import blog_archive
        blog_archive.MAX_FETCH = cfg["blog_archive_fetch"]
        blog_archive.MAX_DIGEST_BATCHES = cfg["blog_archive_digest_batches"]
        if not retry and cfg["blog_archive"] and blog_archive.archive_blogs():
            print("블로그 지난 글 보관·정리 중…", flush=True)
            archives = blog_archive.run()
    except Exception as exc:
        print("블로그 보관 중 문제: %s" % exc, flush=True)

    prev = load_json(LAST_PATH, {})
    record = {
        "ran_at": now.isoformat(timespec="seconds"),
        "source": args.source,
        "new_videos": len(fetch.get("queued", [])),
        "summarized": summ["done"],
        "transcript_upgrades": upgrades,
        "with_transcript": sum(1 for q in fetch.get("queued", []) if q.get("transcript")) + upgrades,
        "pending": summ["pending"],
        "failed": summ["failed"],
        "claude_code": summ["claude"],
        "yt_dlp": fetch.get("yt_dlp", False),
        "channel_errors": [c["name"] for c in fetch.get("channels", []) if not c.get("ok")],
        # 재수집은 일부 채널만 보므로 '이번 시각 몫 처리됨' 기준 시각은 바꾸지 않는다
        "last_success_at": (now.isoformat(timespec="seconds") if fetched_ok and not retry
                            else prev.get("last_success_at")),
        "target": args.target,
        "archives": archives,
    }
    if getattr(args, "auto_retry", False):
        slot = latest_slot(now).isoformat()
        ar = prev.get("auto_retry") or {}
        record["auto_retry"] = {"slot": slot, "count": (ar.get("count", 0) if ar.get("slot") == slot else 0) + 1}
    elif retry:
        record["auto_retry"] = prev.get("auto_retry")
    save_json(LAST_PATH, record)
    build.main()  # 상태 반영

    msg = "%s · 새 영상·글 %d개 · 요약 %d개" % ("다시 수집 완료" if retry else "완료", record["new_videos"], record["summarized"])
    if upgrades:
        msg += " · 자막으로 다시 요약 %d개" % upgrades
    if record["pending"]:
        msg += " · 대기 %d개" % record["pending"]
        if not summ["claude"]:
            msg += " (Claude Code 없음)"
    if record["channel_errors"]:
        msg += " · 수집 실패: " + ", ".join(record["channel_errors"])
    print(msg, flush=True)
    if retry:
        return 0 if not record["channel_errors"] else 1
    return 0 if fetched_ok else 1


if __name__ == "__main__":
    sys.exit(main())
