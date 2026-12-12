#!/bin/zsh
# Build AsyncScout floating panel into Application Support (or $1).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="${1:-$HOME/Library/Application Support/AsyncScout}"
BIN_DIR="$OUT_DIR/bin"
APP_DIR="$OUT_DIR/AsyncScoutWidget.app"
MACOS_DIR="$APP_DIR/Contents/MacOS"
RES_DIR="$APP_DIR/Contents/Resources"

mkdir -p "$BIN_DIR" "$MACOS_DIR" "$RES_DIR"

echo "Compiling AsyncScoutWidget → $BIN_DIR/AsyncScoutWidget"
setopt NULL_GLOB
sources=("$ROOT"/Sources/*.swift)
if (( ${#sources[@]} == 0 )); then
  echo "No Swift sources under $ROOT/Sources" >&2
  exit 1
fi
/usr/bin/swiftc -O -parse-as-library \
  -target arm64-apple-macos13.0 \
  -sdk "$(xcrun --show-sdk-path)" \
  -framework AppKit -framework SwiftUI -framework Foundation \
  -o "$BIN_DIR/AsyncScoutWidget" \
  "${sources[@]}"

# Minimal agent app (no Dock icon) so LaunchAgent can keep a GUI session.
cp "$BIN_DIR/AsyncScoutWidget" "$MACOS_DIR/AsyncScoutWidget"
cp "$ROOT/render-digest.py" "$OUT_DIR/render-digest.py"
cp "$ROOT/render-digest.py" "$RES_DIR/render-digest.py"
cat > "$APP_DIR/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>AsyncScoutWidget</string>
  <key>CFBundleIdentifier</key>
  <string>com.miguoliang.asyncscout.widget</string>
  <key>CFBundleName</key>
  <string>AsyncScoutWidget</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

echo "Built:"
echo "  $BIN_DIR/AsyncScoutWidget"
echo "  $APP_DIR"
