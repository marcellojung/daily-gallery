#!/bin/zsh
# 데일리 갤러리 맥 앱 빌드: ./build.sh  (Apple Command Line Tools만 필요)
set -euo pipefail
ROOT="${0:A:h}"
APP="$ROOT/dist/데일리 갤러리.app"
CACHE="$ROOT/.build/module-cache"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$CACHE"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>DailyGallery</string>
<key>CFBundleIdentifier</key><string>local.dailygallery.app</string>
<key>CFBundleName</key><string>데일리 갤러리</string>
<key>CFBundleDisplayName</key><string>데일리 갤러리</string>
<key>CFBundleVersion</key><string>3</string>
<key>CFBundleShortVersionString</key><string>2.0.0</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSPrincipalClass</key><string>NSApplication</string>
<key>DGNotify</key><true/>
<key>LSApplicationCategoryType</key><string>public.app-category.finance</string>
</dict></plist>
PLIST
xcrun swiftc -O -module-cache-path "$CACHE" -target arm64-apple-macosx14.0 \
  -framework SwiftUI -framework AppKit -framework WebKit -framework UserNotifications \
  "$ROOT"/app/Sources/*.swift -o "$APP/Contents/MacOS/DailyGallery"
xcrun swift -module-cache-path "$CACHE" "$ROOT/app/tools/icon.swift" "$ROOT/.build/AppIcon.iconset"
/usr/bin/python3 "$ROOT/app/tools/iconpack.py" "$ROOT/.build/AppIcon.iconset" "$APP/Contents/Resources/AppIcon.icns"
/usr/bin/codesign --force --deep --sign - "$APP"
print "Built: $APP"
