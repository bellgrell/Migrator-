#!/usr/bin/env bash
# Register MigraAudit in the Linux application menu.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="${HOME:?HOME is not set}"
BIN_DIR="$HOME_DIR/.local/bin"
APP_DIR="$HOME_DIR/.local/share/applications"
ICON_DIR="$HOME_DIR/.local/share/icons/hicolor/256x256/apps"

mkdir -p "$BIN_DIR" "$APP_DIR" "$ICON_DIR"

cat > "$BIN_DIR/migraaudit" <<EOF
#!/bin/sh
cd "$ROOT" || exit 1
exec ./start-gui.sh
EOF
chmod +x "$BIN_DIR/migraaudit"

cp "$ROOT/packaging/migraaudit.png" "$ICON_DIR/migraaudit.png"

cat > "$APP_DIR/migraaudit.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=MigraAudit
Comment=数据库数据迁移审计平台
Exec=$BIN_DIR/migraaudit
Path=$ROOT
Icon=$ICON_DIR/migraaudit.png
Terminal=false
Categories=Development;Database;
Keywords=database;migration;audit;sql;
EOF
chmod +x "$APP_DIR/migraaudit.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

echo "已安装："
echo "  启动器  $BIN_DIR/migraaudit"
echo "  菜单项  $APP_DIR/migraaudit.desktop"
echo "  图标    $ICON_DIR/migraaudit.png"
echo
echo "现在可以在应用菜单中搜索 MigraAudit，或直接运行：migraaudit"
