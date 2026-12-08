#!/bin/zsh
# Build the macOS native WKWebView app (方案 A：原生窗口内嵌 Web 控制台).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/MigraAudit.app"
BIN="$APP/Contents/MacOS/MigraAudit"

echo "构建 MigraAudit.app（WKWebView 原生窗口）…"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/desktop/Info.plist" "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"
swiftc -O -framework Cocoa -framework WebKit -o "$BIN" "$ROOT/desktop/MigraAudit.swift"
chmod +x "$BIN"
if [ -f "$ROOT/desktop/MigraAudit.icns" ]; then
  cp "$ROOT/desktop/MigraAudit.icns" "$APP/Contents/Resources/MigraAudit.icns"
fi
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [ -x "$LSREGISTER" ]; then
  "$LSREGISTER" -f "$APP" >/dev/null 2>&1 || true
fi
echo "完成：$APP"
