"""데일리 갤러리 윈도우 앱.

  pythonw windows\\app.py              앱 열기 (바탕 화면 바로가기가 부르는 것)
  pythonw windows\\app.py --schedule   자동 수집 한 번 (작업 스케줄러가 부르는 것)
  python windows/app.py --no-window    창 없이 주소만 보여 주기 (맥·리눅스에서 시험할 때)

창은 윈도우에 들어 있는 Edge의 앱 창을 쓴다. 평소 쓰는 Edge와는 따로 된 자리(프로필)라 서로 섞이지 않는다.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import tasks  # noqa: E402
from server import HERE, HIDE, ROOT, WIN, osdep  # noqa: E402

RUN = os.path.join(ROOT, "data", "windows-app.json")  # 지금 열려 있는 앱의 주소. 두 번 열면 같은 앱에 창만 하나 더 띄운다
APP = os.path.join(HERE, "app.py")


def pythonw():
    p = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return p if os.path.exists(p) else sys.executable


def browser():
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            p = os.path.join(os.environ.get(base) or "", rel)
            if os.environ.get(base) and os.path.exists(p):
                return p
    return ""


def window(url):
    exe = browser()
    if not exe:
        import webbrowser
        webbrowser.open(url)
        return
    profile = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "DailyGallery", os.path.basename(exe)[:-4])
    subprocess.Popen([exe, "--app=" + url, "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check", "--window-size=1240,840"])


def running():
    """이미 열려 있는 앱의 주소. 없으면 "" """
    try:
        with open(RUN, encoding="utf-8") as f:
            r = json.load(f)
        if not osdep.alive(r["pid"]):
            return ""
        req = urllib.request.Request("http://%s/windows/app.ico" % r["host"], headers={"Cookie": "dg=" + r["token"]})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as x:
            return "http://%s/open?k=%s" % (r["host"], r["token"]) if x.status == 200 else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def schedule(on, settings):
    """예약을 등록하거나 지운다. 등록됐으면 True"""
    if not on:
        tasks.remove(osdep.TASK)
        return osdep.task_info()["registered"]
    at = tasks.times(settings)
    tasks.register(osdep.TASK, pythonw(), APP, ROOT, at)
    tasks.start(osdep.TASK)  # 앱을 켤 때 놓친 것이 있으면 따라잡는다. 할 일이 없으면 바로 끝난다
    return True


def collect():
    """자동 수집 한 번. 기록은 data/schedule.log"""
    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    with open(os.path.join(ROOT, "data", "schedule.log"), "ab") as log:
        return subprocess.call([server.python(), os.path.join(ROOT, "scripts", "update.py"), "--source", "schedule"],
                               stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=ROOT, env=server.env(), **HIDE)


def main():
    if "--schedule" in sys.argv:
        return collect()
    show = "--no-window" not in sys.argv
    url = running()
    if url:
        window(url) if show else print(url)
        return 0
    g = server.Gallery(schedule=schedule if WIN else None)
    s = server.bind(g)
    with open(RUN + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "host": s.host, "token": s.token}, f)
    os.replace(RUN + ".tmp", RUN)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    if WIN:
        threading.Thread(target=g.apply_schedule, daemon=True).start()
    window(s.url) if show else print(s.url, flush=True)
    began, seen = time.time(), False
    try:
        while True:
            time.sleep(3)
            g.look()
            seen = seen or bool(g.pages)
            if g.idle(time.time()) and (seen or time.time() - began > server.FIRST) and show:
                break
    except KeyboardInterrupt:
        pass
    finally:
        s.shutdown()
        try:
            os.unlink(RUN)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
