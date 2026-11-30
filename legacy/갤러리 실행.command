#!/bin/zsh
set -euo pipefail
ROOT="${0:A:h}"
if [[ ! -d "$ROOT/dist/퇴근없는 갤러리.app" ]]; then
    "$ROOT/build.sh"
fi
/usr/bin/open "$ROOT/dist/퇴근없는 갤러리.app"
