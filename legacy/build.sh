#!/bin/zsh
set -euo pipefail
ROOT="${0:A:h}"
APP="$ROOT/dist/퇴근없는 갤러리.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$ROOT/.build/module-cache"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>DailyGallery</string>
<key>CFBundleIdentifier</key><string>local.aidaily.gallery</string>
<key>CFBundleName</key><string>퇴근없는 갤러리</string>
<key>CFBundleDisplayName</key><string>퇴근없는 갤러리</string>
<key>CFBundleVersion</key><string>2</string>
<key>CFBundleShortVersionString</key><string>1.1.0</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSPrincipalClass</key><string>NSApplication</string>
<key>LSApplicationCategoryType</key><string>public.app-category.lifestyle</string>
</dict></plist>
PLIST
xcrun swiftc -O -module-cache-path "$ROOT/.build/module-cache" -target arm64-apple-macosx14.0 -framework SwiftUI -framework AppKit "$ROOT"/Sources/*.swift -o "$APP/Contents/MacOS/DailyGallery"
xcrun swiftc -O -module-cache-path "$ROOT/.build/module-cache" -target arm64-apple-macosx14.0 "$ROOT/Sources/Models.swift" "$ROOT/Sources/RecordReader.swift" "$ROOT/Sources/Repository.swift" "$ROOT/Sources/CodexWriter.swift" "$ROOT/Sources/DailyEngine.swift" "$ROOT/Sources/BackgroundScheduler.swift" "$ROOT/Worker/WorkerMain.swift" -o "$APP/Contents/MacOS/GalleryWorker"
xcrun swift -module-cache-path "$ROOT/.build/module-cache" "$ROOT/tools/icon.swift" "$ROOT/.build/AppIcon.iconset"
python3 "$ROOT/tools/iconpack.py" "$ROOT/.build/AppIcon.iconset" "$APP/Contents/Resources/AppIcon.icns"
/usr/bin/codesign --force --sign - "$APP/Contents/MacOS/GalleryWorker"
/usr/bin/codesign --force --deep --sign - "$APP"
print "Built: $APP"
