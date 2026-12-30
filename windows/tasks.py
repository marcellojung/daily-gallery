"""작업 스케줄러에 자동 수집을 등록·해제한다. 맥의 launchd 예약과 같은 일을 한다.

30분마다, 그리고 관리 탭에서 정한 시각에 app.py --schedule을 부른다. 컴퓨터가 꺼졌거나 잠들어 놓친 것은 켜진 뒤 바로 따라잡는다.
관리자 권한은 필요 없고, 로그인해 있을 때만 돈다.
"""
import os
import re
import subprocess
import tempfile
from xml.sax.saxutils import escape

NO_WINDOW = 0x08000000


def times(settings):
    out = [t for t in settings.get("update_times") or [] if re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(t))]
    return out or ["08:00", "16:30"]


def xml(pythonw, app, root, at, user):
    daily = "".join("<CalendarTrigger><StartBoundary>2026-01-01T%s:00</StartBoundary><Enabled>true</Enabled>"
                    "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>" % t for t in at)
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>데일리 갤러리 자동 수집 (앱의 관리 탭에서 켜고 끔)</Description></RegistrationInfo>
  <Triggers><TimeTrigger><Repetition><Interval>PT30M</Interval></Repetition><StartBoundary>2026-01-01T00:00:00</StartBoundary><Enabled>true</Enabled></TimeTrigger>%s</Triggers>
  <Principals><Principal id="Author"><UserId>%s</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT3H</ExecutionTimeLimit><Enabled>true</Enabled></Settings>
  <Actions Context="Author"><Exec><Command>%s</Command><Arguments>%s</Arguments><WorkingDirectory>%s</WorkingDirectory></Exec></Actions>
</Task>""" % ((daily, escape(user), escape(pythonw), escape('"%s" --schedule' % app), escape(root)))


def _run(*args):
    return subprocess.run(["schtasks.exe"] + list(args), capture_output=True, timeout=30, creationflags=NO_WINDOW)


def register(name, pythonw, app, root, at):
    """등록(있으면 바꿈). 실패하면 이유를 담은 RuntimeError"""
    user = "%s\\%s" % (os.environ.get("USERDOMAIN", "."), os.environ.get("USERNAME", ""))
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as f:
            f.write(xml(pythonw, app, root, at, user))
        r = _run("/Create", "/F", "/TN", name, "/XML", path)
    finally:
        os.unlink(path)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).decode("mbcs", "ignore").strip()[:200] or "schtasks %d" % r.returncode)


def remove(name):
    _run("/Delete", "/F", "/TN", name)


def start(name):
    _run("/Run", "/TN", name)
