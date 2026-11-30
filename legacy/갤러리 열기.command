#!/bin/zsh
ROOT="${0:A:h}"
/usr/bin/python3 "$ROOT/scripts/build.py" >/dev/null 2>&1
/usr/bin/open "$ROOT/index.html"
