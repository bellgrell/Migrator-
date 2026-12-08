#!/usr/bin/env bash
# 方案 A：原生窗口内嵌本地 Web 控制台（macOS WKWebView / Linux WebKit2GTK）。
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -s)" in
  Darwin)
    if [ ! -d "MigraAudit.app" ]; then
      echo "请先运行 ./desktop/build_app.sh 构建 MigraAudit.app"
      exit 1
    fi
    exec open "$PWD/MigraAudit.app"
    ;;
  Linux)
    exec ./start-linux-gui.sh
    ;;
  *)
    echo "不支持的系统：$(uname -s)"
    exit 1
    ;;
esac
