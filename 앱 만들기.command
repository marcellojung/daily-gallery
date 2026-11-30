#!/bin/zsh
# 더블클릭: 앱을 빌드하고 실행합니다.
ROOT="${0:A:h}"
cd "$ROOT"
if "$ROOT/build.sh"; then
  /usr/bin/open "$ROOT/dist/데일리 갤러리.app"
  print "\n✓ 완료. 앱을 Dock에 고정해 두면 편해요. 이 창은 닫아도 됩니다."
else
  print "\n⚠ 빌드에 실패했어요. 위 오류 메시지를 Claude에게 붙여넣어 주세요."
fi
