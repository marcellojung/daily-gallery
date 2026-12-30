"""윈도우에 데일리 갤러리를 놓는다: 필요한 것을 확인하고, 바탕 화면과 시작 메뉴에 바로가기를 만들고, 앱을 연다.

  설치.bat (두 번 누르기)         설치. 폴더를 옮겼으면 옮긴 자리에서 다시 누르면 된다
  py windows\\setup.py --remove    자동 수집 예약과 바로가기를 지운다. 모은 자료와 설정은 그대로 둔다
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NAME = "데일리 갤러리"
# 값은 환경 변수로 넘긴다. 바로가기 파일은 영어 이름으로 만든 뒤 한글로 바꾼다(한글 윈도우가 아니면 한글 이름으로 저장하다 실패함)
SHORTCUT = r"""
$ErrorActionPreference = 'Stop'
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  if (-not $dir) { continue }
  $to = Join-Path $dir ($env:DG_NAME + '.lnk')
  if (Test-Path -LiteralPath $to) { Remove-Item -LiteralPath $to -Force }
  if ($env:DG_REMOVE) { continue }
  $tmp = Join-Path $dir 'DailyGallery.lnk'
  $s = $sh.CreateShortcut($tmp)
  $s.TargetPath = $env:DG_EXE; $s.Arguments = '"' + $env:DG_APP + '"'; $s.WorkingDirectory = $env:DG_ROOT; $s.IconLocation = $env:DG_ICON
  $s.Save()
  Move-Item -LiteralPath $tmp -Destination $to -Force
}
"""


def shortcuts(remove=False):
    import app
    r = app.osdep.powershell(SHORTCUT, {"DG_NAME": NAME, "DG_REMOVE": "1" if remove else "", "DG_EXE": app.pythonw(), "DG_APP": app.APP,
                                        "DG_ROOT": ROOT, "DG_ICON": os.path.join(HERE, "app.ico")}, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "ignore").strip()[:300])


def main():
    if sys.platform != "win32":
        print("윈도우에서만 쓰는 설치 파일이에요. 맥에서는 '앱 만들기.command'를 쓰세요.")
        return 1
    if sys.version_info < (3, 9):
        print("파이썬 3.9 이상이 필요해요. 지금은 %s예요." % sys.version.split()[0])
        return 1
    sys.path.insert(0, HERE)
    import app
    osdep = app.osdep
    if "--remove" in sys.argv:
        app.tasks.remove(osdep.TASK)
        shortcuts(remove=True)
        print("자동 수집 예약과 바로가기를 지웠어요. 모은 자료와 설정은 %s 폴더에 그대로 있어요." % ROOT)
        return 0
    if not os.path.exists(osdep.CURL):
        print("윈도우 10(1803) 이상이 필요해요. (curl.exe가 없어요)")
        return 1
    print("[있음] 파이썬 %s" % sys.version.split()[0])
    print("[있음] 창을 띄울 브라우저" if app.browser() else "[없음] Edge와 Chrome이 없어서 평소 쓰는 브라우저에서 열어요")
    print("[있음] Claude Code" if osdep.tool("claude") else "[없음] Claude Code - 유튜브·블로그 요약에만 필요해요. PowerShell에서: winget install Anthropic.ClaudeCode")
    print("[있음] yt-dlp" if osdep.tool("yt-dlp") else "[없음] yt-dlp - 자막으로 요약할 때 필요해요. PowerShell에서: winget install --id yt-dlp.yt-dlp")
    try:
        shortcuts()
        print("바탕 화면과 시작 메뉴에 '%s' 바로가기를 만들었어요." % NAME)
    except Exception as e:  # noqa: BLE001
        print("바로가기를 만들지 못했어요(%s). windows\\app.py를 pythonw로 열어도 돼요." % e)
    if "--no-open" not in sys.argv:
        subprocess.Popen([app.pythonw(), app.APP], cwd=ROOT)
        print("앱을 여는 중이에요. 이 창은 닫아도 돼요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
