#!/usr/bin/env bash
# Linux native WebKit2GTK window for the local MigraAudit console.
set -euo pipefail
cd "$(dirname "$0")"
if ! python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1")' >/dev/null 2>&1; then
  echo "缺少 GTK3 / WebKit2GTK。"
  echo "Ubuntu/Debian: sudo apt install python3-gi gir1.2-webkit2-4.1 libgtk-3-0"
  exit 1
fi
export MIGAUDIT_ROOT="$PWD"
exec python3 -m migaudit.linux_gui
