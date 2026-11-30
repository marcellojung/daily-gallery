#!/bin/zsh
set -euo pipefail
ROOT="${0:A:h}"
mkdir -p "$ROOT/.build/module-cache"
xcrun swiftc -module-cache-path "$ROOT/.build/module-cache" "$ROOT/Sources/Models.swift" "$ROOT/Sources/RecordReader.swift" "$ROOT/Sources/Repository.swift" "$ROOT/Sources/CodexWriter.swift" "$ROOT/Sources/DailyEngine.swift" "$ROOT/Sources/BackgroundScheduler.swift" "$ROOT/Tests/CoreTests.swift" -o "$ROOT/.build/CoreTests"
GALLERY_TEST_DIRECTORY="$ROOT/.test-data" "$ROOT/.build/CoreTests" "$@"
