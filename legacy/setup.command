#!/bin/zsh
# 데일리 갤러리 설치 (한 번만 더블클릭)
#  1) 이 폴더를 ~/ai_project/daily-gallery 로 옮김
#  2) 예전 Codex 자동 일기 예약(local.aidaily.gallery.daily) 해제
#  3) 유튜브 새 영상 수집 예약 등록 (매일 07:40, 19:40)
#  4) (선택) 자막 도구 yt-dlp 설치
set -euo pipefail

SRC="${0:A:h}"
DEST="$HOME/ai_project/daily-gallery"
LABEL="local.dailygallery.youtube-fetch"
AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"
OLD_LABEL="local.aidaily.gallery.daily"
OLD_AGENT="$HOME/Library/LaunchAgents/$OLD_LABEL.plist"

ask() { local a; print -n "$1 [y/N] "; read a; [[ "$a" == [yY]* ]]; }

print "\n=== 데일리 갤러리 설치 ===\n"

# 1) 폴더 이동
if [[ "$SRC" != "$DEST" ]]; then
  if [[ -e "$DEST" ]]; then
    print "⚠ $DEST 가 이미 있어요. 옮기지 않고 멈출게요. 기존 폴더를 확인해 주세요."
    exit 1
  fi
  mkdir -p "$HOME/ai_project"
  mv "$SRC" "$DEST"
  print "✓ 폴더 이동: $SRC → $DEST"
else
  print "✓ 이미 $DEST 에 있어요."
fi
cd "$DEST"
chmod +x "$DEST"/*.command 2>/dev/null || true

# 2) 예전 자동 일기 예약 해제
if [[ -f "$OLD_AGENT" ]] || launchctl print "gui/$UID/$OLD_LABEL" >/dev/null 2>&1; then
  if ask "예전 Codex 자동 일기(15분마다 실행) 예약을 끌까요? (일기 데이터는 그대로 남아요)"; then
    launchctl bootout "gui/$UID/$OLD_LABEL" 2>/dev/null || true
    mkdir -p "$DEST/legacy"
    [[ -f "$OLD_AGENT" ]] && mv "$OLD_AGENT" "$DEST/legacy/$OLD_LABEL.plist.disabled"
    print "✓ 예전 예약 해제"
  fi
fi

# 3) 유튜브 수집 예약
PY=/usr/bin/python3
mkdir -p "$HOME/Library/LaunchAgents" "$DEST/data"
cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$PY</string><string>$DEST/scripts/fetch_youtube.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DEST</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>StartCalendarInterval</key><array>
    <dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>40</integer></dict>
    <dict><key>Hour</key><integer>19</integer><key>Minute</key><integer>40</integer></dict>
  </array>
  <key>StandardOutPath</key><string>$DEST/data/launchd.log</string>
  <key>StandardErrorPath</key><string>$DEST/data/launchd-error.log</string>
</dict></plist>
PLIST
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$AGENT"
print "✓ 유튜브 수집 예약 등록 (매일 07:40, 19:40)"

# 4) yt-dlp
if ! command -v yt-dlp >/dev/null && [[ ! -x /opt/homebrew/bin/yt-dlp ]] && [[ ! -x /usr/local/bin/yt-dlp ]]; then
  if command -v brew >/dev/null; then
    if ask "자막 기반 요약을 위해 yt-dlp를 설치할까요? (brew install yt-dlp)"; then
      brew install yt-dlp
    fi
  else
    print "ℹ Homebrew가 없어 yt-dlp는 건너뛰어요. 영상 설명만으로 요약해요."
  fi
fi

# 첫 수집 + 갤러리 열기
print "\n첫 수집을 실행할게요 (최근 24시간 영상)…"
"$PY" "$DEST/scripts/fetch_youtube.py" || print "⚠ 첫 수집 중 오류가 있었어요. data/fetch.log를 확인해 주세요."
open "$DEST/index.html"

print "\n완료! 이제 Claude 대화창에서 + → 폴더 추가로 $DEST 를 연결하고 '연결했어'라고 알려주세요."
