#!/usr/bin/env python3
"""전체 업데이트: 새 영상 수집(최근 24시간) → Claude Code 요약 → 갤러리 페이지 갱신.

앱의 '지금 업데이트' 버튼과 launchd 예약이 모두 이 스크립트를 실행한다.
  python3 scripts/update.py                   # 수동 실행 (항상 실행)
  python3 scripts/update.py --source schedule # 예약 실행: 08:00/16:30 이후 아직 안 돌았을 때만 실행
  python3 scripts/update.py --target retry    # 지난번 수집에 실패한 채널만 다시 수집 + 남은 요약 처리
  python3 scripts/update.py --target rebuild  # 영상 확인 없이 파일 → DB → 페이지만 다시 만들기
                                              # (인포그래픽·데이터 표·아이디어 탭의 '다시 읽기' 버튼)
"""
import argparse
import fcntl
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, KST, ensure_dirs, load_json, now_kst, save_json  # noqa: E402

LAST_PATH = os.path.join(DATA_DIR, "last_update.json")
RUNNING_PATH = os.path.join(DATA_DIR, "running.json")
AUTO_RETRY_MAX = 3          # 예약 실행에서 채널 수집이 실패하면 같은 시각 몫 안에서 자동으로 다시 시도하는 횟수
AUTO_RETRY_GAP_MIN = 25     # 자동 재시도 간격(분) — launchd가 30분마다 깨운다
SLOTS = ((8, 0), (16, 30))  # 자동 실행 시각 (한국시간). 앱의 launchd 등록 시각과 맞춘다.


def latest_slot(now):
    today = [now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in SLOTS]
    past = [t for t in today if t <= now]
    if past:
        return past[-1]
    h, m = SLOTS[-1]
    return (now - timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)


def auto_retry_due(now):
    """예약 실행 몫은 끝났지만 실패한 채널이 있으면 자동 재시도할 차례인지."""
    rec = load_json(LAST_PATH, {})
    if not rec.get("channel_errors"):
        return False
    slot = latest_slot(now).isoformat()
    ar = rec.get("auto_retry") or {}
    count = ar.get("count", 0) if ar.get("slot") == slot else 0
    if count >= AUTO_RETRY_MAX:
        return False
    try:
        last = datetime.fromisoformat(rec.get("ran_at", "")).astimezone(KST)
    except ValueError:
        return True
    return now - last >= timedelta(minutes=AUTO_RETRY_GAP_MIN)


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


UPGRADE_DAYS = 3
UPGRADE_MAX = 6


def queue_transcript_upgrades(fetch_youtube):
    """설명 기반으로 요약된 최근 영상에 자막이 생겼으면 다시 요약하도록 queue에 넣는다."""
    import glob
    import build
    from common import QUEUE_DIR, SUMMARY_DIR, save_json as _save
    ytdlp = fetch_youtube.find_ytdlp()
    if not ytdlp:
        return 0
    tried_path = os.path.join(DATA_DIR, "transcript_tried.json")
    tried = load_json(tried_path, {})
    cutoff = (now_kst() - timedelta(days=UPGRADE_DAYS)).isoformat()
    added = 0
    for path in sorted(glob.glob(os.path.join(SUMMARY_DIR, "*", "*.md")), reverse=True):
        if added >= UPGRADE_MAX:
            break
        with open(path, encoding="utf-8", errors="ignore") as f:
            meta, _ = build.split_frontmatter(f.read())
        vid = meta.get("id") or os.path.basename(path)[:-3]
        if meta.get("source") != "description" or (meta.get("published") or "") < cutoff:
            continue
        if tried.get(vid, 0) >= 2 or os.path.exists(os.path.join(QUEUE_DIR, vid + ".json")):
            continue
        print("자막 확인 중: %s" % meta.get("title", vid), flush=True)
        transcript, lang = fetch_youtube.fetch_transcript(ytdlp, vid)
        if not transcript:
            tried[vid] = tried.get(vid, 0) + 1
            continue
        _save(os.path.join(QUEUE_DIR, vid + ".json"), {
            "id": vid, "channel": meta.get("channel", ""), "title": meta.get("title", ""),
            "url": meta.get("url") or "https://www.youtube.com/watch?v=" + vid,
            "published": meta.get("published", ""), "description": "",
            "transcript": transcript, "transcript_lang": lang,
            "queued_at": now_kst().isoformat(), "upgrade": True,
        })
        added += 1
    save_json(tried_path, tried)
    return added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="manual", choices=["manual", "app", "schedule"])
    ap.add_argument("--target", default="youtube", choices=["youtube", "retry", "rebuild"],
                    help="youtube: 새 영상 확인·요약·페이지 갱신(기본) / retry: 실패한 채널만 다시 수집 / rebuild: 페이지·DB만 다시 만들기")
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
    if args.source == "schedule" and covered(now):
        if not auto_retry_due(now):
            return 0  # 이번 시각(08:00/16:30) 몫은 이미 처리됨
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
        return run(args, now)
    finally:
        clear_running()


def run(args, now):
    retry = args.target == "retry"
    print("실패한 채널 다시 수집 중…" if retry else "새 영상 확인 중…", flush=True)
    import fetch_youtube
    import summarize_local
    import build

    fetch = fetch_youtube.main(["--no-build"] + (["--only-failed"] if retry else [])) or {}
    fetched_ok = any(c.get("ok") for c in fetch.get("channels", []))
    # 블로그(blogs.md) 새 글 확인 — 결과는 fetch_status.json에 합쳐진다
    try:
        import fetch_blogs
        blog = fetch_blogs.main(["--only-failed"] if retry else [])
        fetched_ok = fetched_ok or any(c.get("ok") for c in blog.get("channels", []))
        fetch = dict(fetch, queued=list(fetch.get("queued", [])) + blog.get("queued", []))
    except Exception as exc:  # 블로그 쪽 문제로 유튜브 업데이트가 멈추지 않게
        print("블로그 확인 실패: %s" % exc, flush=True)
    status_now = load_json(os.path.join(DATA_DIR, "fetch_status.json"), {}) or {}
    fetch = dict(fetch, channels=status_now.get("channels", fetch.get("channels", [])))
    upgrades = queue_transcript_upgrades(fetch_youtube)
    print("요약 중…", flush=True)
    summ = summarize_local.run()
    build.main()
    archives = []
    try:  # 지난 글 전체 보관·요약·인사이트 노트 (blogs.md에 '보관'이 적힌 블로그만, 한 번에 조금씩)
        import blog_archive
        if not retry and blog_archive.archive_blogs():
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
