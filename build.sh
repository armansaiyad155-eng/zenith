#!/bin/bash
# Deploys Cash. Code goes to ~/Library/Application Support/Cash/src (what the app runs).
# The .app bundle is only (re)built when the launcher, Info.plist or icon change, or with --app,
# so macOS keeps the permissions you granted (they are tied to the bundle's signature).
set -euo pipefail
cd "$(dirname "$0")"
APP=/Applications/Cash.app
DATA="$HOME/Library/Application Support/Cash"
SRC="$DATA/src"

mkdir -p "$SRC"
rsync -a --delete --exclude assets/Cash.iconset --exclude __pycache__ ./ "$SRC/"

STAMP=$(cat launcher.c assets/Cash.icns build.sh | shasum | cut -c1-12)
if [ "${1:-}" != "--app" ] && [ -f "$APP/Contents/Resources/.stamp" ] && [ "$(cat "$APP/Contents/Resources/.stamp")" = "$STAMP" ]; then
  echo "Deployed code to $SRC (app bundle unchanged)"; exit 0
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp assets/Cash.icns "$APP/Contents/Resources/Cash.icns"
PYC=/Library/Frameworks/Python.framework/Versions/3.13
clang -O2 -arch arm64 -I"$PYC/include/python3.13" launcher.c -L"$PYC/lib" -lpython3.13 \
  -Wl,-rpath,"$PYC/lib" -o "$APP/Contents/MacOS/Cash"
cat > "$APP/Contents/Info.plist" <<'EOF2'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Cash</string>
  <key>CFBundleDisplayName</key><string>Cash</string>
  <key>CFBundleIdentifier</key><string>com.arman.cash</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleExecutable</key><string>Cash</string>
  <key>CFBundleIconFile</key><string>Cash</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSCameraUsageDescription</key><string>Cash watches your hand to move its cursor and respond to gestures. Video never leaves your Mac.</string>
  <key>NSMicrophoneUsageDescription</key><string>Cash listens for "Cash" and for your commands. Speech is transcribed on your Mac.</string>
  <key>NSAppleEventsUsageDescription</key><string>Cash controls apps like Music and Finder when you ask it to.</string>
</dict></plist>
EOF2
echo "$STAMP" > "$APP/Contents/Resources/.stamp"
codesign --force -s - --identifier com.arman.cash "$APP" 2>/dev/null || true
touch "$APP"
echo "Built $APP (new signature: macOS will ask for permissions again once)"
