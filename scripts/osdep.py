"""맥과 윈도우에서 다르게 해야 하는 일만 모아 둔 곳 (Python 3.9 호환, 표준 라이브러리만 사용).

다른 스크립트는 이 파일의 함수만 부르고 운영체제를 따지지 않는다. 윈도우 창·예약 등록·설치는 windows/ 폴더에 있다.
"""
import base64
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone, tzinfo
from xml.parsers.expat import ExpatError

WIN = sys.platform == "win32"
HOME = os.path.expanduser("~")

if WIN:
    import ctypes
    import msvcrt
    for _s in (sys.stdin, sys.stdout, sys.stderr):  # 윈도우 기본값(cp949)으로는 이모지 등을 찍다가 멈춘다
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")

    _replace = os.replace

    def _patient_replace(src, dst, **kw):
        """윈도우는 다른 프로그램이 읽고 있는 파일을 바꿔 끼우지 못한다. 잠깐씩 기다렸다 다시 해 본다(최대 3초쯤)"""
        for i in range(60):
            try:
                return _replace(src, dst, **kw)
            except PermissionError:
                if i == 59:
                    raise
                time.sleep(.05)
    os.replace = _patient_replace
else:
    import fcntl


# ---------------------------------------------------------------- curl
def _curl():
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe") if WIN else "/usr/bin/curl"
    return p if os.path.exists(p) else "curl"


CURL = _curl()
GZ = [] if WIN else ["--compressed"]  # 윈도우에 들어 있는 curl은 압축 풀기 없이 만들어져서 이 옵션을 주면 오류로 끝난다


# ---------------------------------------------------------------- 한 번에 하나만 돌게 하는 잠금
class Busy(OSError):
    """다른 곳에서 잡고 있음"""


def lock(path, wait=0.0):
    """잠금 파일을 잡아 열린 파일을 돌려준다. unlock하거나 프로그램이 끝나면 풀린다. wait초까지 기다려도 안 되면 Busy"""
    f, until = open(path, "a"), time.time() + wait
    while True:
        try:
            if WIN:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.time() >= until:
                f.close()
                raise Busy("다른 곳에서 쓰는 중") from None
            time.sleep(.2)


def unlock(f):
    try:
        if WIN:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(f, fcntl.LOCK_UN)
    except (OSError, ValueError):
        pass
    f.close()


# ---------------------------------------------------------------- 프로그램
def alive(pid):
    """그 번호의 프로그램이 돌고 있나. (윈도우에서 os.kill(pid, 0)은 확인이 아니라 Ctrl+C를 보내므로 쓰면 안 된다)"""
    pid = int(pid)
    if pid <= 0:
        return False
    if not WIN:
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True
        except OSError:
            return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype, k.OpenProcess.argtypes = ctypes.c_void_p, [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.GetExitCodeProcess.argtypes, k.CloseHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)], [ctypes.c_void_p]
    h = k.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5  # 권한이 없다는 답이면 돌고는 있는 것
    code = ctypes.c_uint32(0)
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def keep_awake():
    """이 스크립트가 도는 동안 컴퓨터가 저절로 잠들지 않게 한다. 끝나면 같이 풀린다(뚜껑을 닫으면 그래도 잠듦)."""
    if WIN:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        return
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# ---------------------------------------------------------------- 알림·열기
APP_ID = "DailyGallery"
# 글은 환경 변수로 넘긴다. 스크립트 글자에 끼워 넣지 않으므로 기사 제목에 무엇이 들어 있어도 명령이 되지 않는다
_TOAST = r"""
$ErrorActionPreference = 'Stop'
$k = 'HKCU:\Software\Classes\AppUserModelId\DailyGallery'
if (-not (Test-Path $k)) { New-Item $k -Force | Out-Null }
Set-ItemProperty $k DisplayName $env:DG_APP
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$null = $t.Item(0).AppendChild($x.CreateTextNode($env:DG_TITLE))
$null = $t.Item(1).AppendChild($x.CreateTextNode($env:DG_TEXT))
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('DailyGallery').Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def powershell(script, env=None, timeout=30):
    """윈도우 PowerShell로 script를 돌린다. 값은 env로만 넘길 것"""
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()],
                          env=dict(os.environ, **(env or {})), capture_output=True, timeout=timeout, creationflags=0x08000000)  # CREATE_NO_WINDOW


MAC_APPS = [os.path.join(d, "데일리 갤러리.app", "Contents") for d in
            (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist"), "/Applications", os.path.join(HOME, "Applications"))]


def _app_notify(text, title, go):
    """맥 앱 이름으로 알림을 보낸다. 눌렀을 때 앱이 열리는 것은 이렇게 보낸 알림뿐이다.

    "sent" | "denied"(맥 설정에서 꺼 둠) | ""(앱이 없거나, 아직 허용할지 묻지 않았거나, 보내지 못함)"""
    import plistlib
    for c in MAC_APPS:
        try:
            with open(os.path.join(c, "Info.plist"), "rb") as f:
                if not plistlib.load(f).get("DGNotify"):
                    continue  # 알림을 보낼 줄 모르는 예전 앱. 부르면 창이 하나 더 열린다
            r = subprocess.run([os.path.join(c, "MacOS", "DailyGallery"), "--notify"], capture_output=True, timeout=15,
                               input=json.dumps({"title": title, "text": text, "go": go or ""}).encode())
        except (OSError, ValueError, ExpatError, subprocess.SubprocessError):
            continue
        return {0: "sent", 4: "denied"}.get(r.returncode, "")
    return ""


def notify(text, title, go=None):
    """화면 알림 하나. go = 누르면 갈 곳: "#ideas" 같은 화면 주소나 종목 기호 (맥에서만).

    보냈으면 보낸 방법("app" | "script" | "toast"), 못 보냈으면 "". 윈도우 설정에서 꺼 두었는지는 알 수 없다"""
    try:
        if WIN:
            return "toast" if powershell(_TOAST, {"DG_APP": "데일리 갤러리", "DG_TITLE": title, "DG_TEXT": text}).returncode == 0 else ""
        how = _app_notify(text, title, go)
        if how:
            return "app" if how == "sent" else ""  # 꺼 둔 알림을 다른 이름으로 돌려 보내지 않는다
        return "script" if subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                               "display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run", text, title],
                                          capture_output=True, timeout=15).returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def open_file(path):
    """기본 프로그램으로 연다"""
    if WIN:
        os.startfile(path)
    else:
        subprocess.run(["/usr/bin/open", path], check=False, timeout=10)


def reveal(path):
    """Finder·탐색기에서 그 파일을 골라 보여 준다"""
    if WIN:
        subprocess.Popen('explorer.exe /select,"%s"' % os.path.normpath(path))  # 탐색기는 이 모양의 따옴표만 알아듣는다
    else:
        subprocess.run(["/usr/bin/open", "-R", path], check=False, timeout=10)


# ---------------------------------------------------------------- 도구 찾는 곳
def tool_dirs():
    if not WIN:
        return [HOME + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", HOME + "/.claude/local"]
    local, roam = os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")
    out = [os.path.join(HOME, ".local", "bin"), os.path.join(local, "Microsoft", "WinGet", "Links"), os.path.join(os.path.dirname(sys.executable), "Scripts")]
    py = os.path.join(roam, "Python")  # pip install --user
    try:
        out += [os.path.join(py, d, "Scripts") for d in sorted(os.listdir(py), reverse=True)]
    except OSError:
        pass
    return out


def tool(name):
    """yt-dlp·claude 같은 도구의 자리. 없으면 ""

    윈도우에서는 .exe만 쓴다. npm이 만드는 claude.cmd는 cmd.exe를 거치면서 여러 줄로 된 지시문이 잘리기 때문이다."""
    import shutil
    file = name + ".exe" if WIN else name
    for d in tool_dirs():
        p = os.path.join(d, file)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return shutil.which(file) or ""


# ---------------------------------------------------------------- 뉴욕 시각
class _NewYork(tzinfo):
    """윈도우에는 시간대 자료가 없어서 미국 동부 서머타임(3월 둘째 일요일 02시 ~ 11월 첫째 일요일 02시, 2007년부터)을 직접 계산한다"""
    @staticmethod
    def _edges(y):
        a, b = datetime(y, 3, 8), datetime(y, 11, 1)
        return a + timedelta(days=(6 - a.weekday()) % 7, hours=2), b + timedelta(days=(6 - b.weekday()) % 7, hours=2)

    def dst(self, d):
        a, b = self._edges(d.year)
        t = d.replace(tzinfo=None, fold=0)
        if b - timedelta(hours=1) <= t < b:  # 11월에 두 번 지나는 한 시간: 앞의 것만 서머타임
            return timedelta(0) if d.fold else timedelta(hours=1)
        return timedelta(hours=1) if a <= t < b else timedelta(0)

    def utcoffset(self, d):
        return timedelta(hours=-5) + self.dst(d)

    def tzname(self, d):
        return "EDT" if self.dst(d) else "EST"

    def fromutc(self, d):
        t = d.replace(tzinfo=None)
        a, b = self._edges(t.year)
        a, b = a + timedelta(hours=5), b + timedelta(hours=4)  # 바뀌는 순간의 UTC
        back = b <= t < b + timedelta(hours=1)
        return (t - timedelta(hours=4 if a <= t < b else 5)).replace(tzinfo=self, fold=int(back))


def new_york():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        return _NewYork()


# ---------------------------------------------------------------- 예약
TASK = "DailyGallery Update"  # 윈도우 작업 스케줄러에 등록하는 이름 (windows/tasks.py가 등록)


def task_info():
    """윈도우 예약이 있는지, 몇 시로 등록됐는지"""
    import re
    try:
        r = subprocess.run(["schtasks.exe", "/Query", "/TN", TASK, "/XML"], capture_output=True, timeout=15, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return {"registered": False, "times": []}
    if r.returncode != 0:
        return {"registered": False, "times": []}
    x = r.stdout.replace(b"\0", b"").decode("utf-8", "ignore")  # 시각만 읽으면 되니 글자 방식은 가리지 않는다
    return {"registered": True, "times": sorted(re.findall(r"<CalendarTrigger>.*?<StartBoundary>[\d-]+T(\d\d:\d\d)", x, re.S))}


def words(text):
    """화면에 나오는 '맥 알림', '⌘Enter' 같은 말을 윈도우에 맞게. 맥에서는 그대로"""
    if not WIN:
        return text
    global _words
    if _words is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("dg_words", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "windows", "words.py"))
        _words = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_words)
    return _words.fix(text)


_words = None
UTC = timezone.utc
