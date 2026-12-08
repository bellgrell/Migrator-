#!/usr/bin/env bash
set -euo pipefail

# Usage: packaging/qt/build-linux-portable.sh /path/to/migrator_gui
BIN="${1:-build-qt/migrator_gui}"
[[ -x "$BIN" ]] || { echo "binary not found: $BIN" >&2; exit 1; }
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="Migrator-Qt-linux-x86_64"
OUT="$ROOT/release/$NAME"
rm -rf "$OUT"
mkdir -p "$OUT/bin" "$OUT/lib" "$OUT/plugins/platforms"

cp "$BIN" "$OUT/bin/migrator_gui"
chmod +x "$OUT/bin/migrator_gui"
cp -a "$ROOT/config" "$OUT/config"

# Bundle the non-system libraries needed by the GUI and the xcb platform plugin.
copy_lib() {
  local path="$1"
  [[ -n "$path" && -f "$path" ]] || return 0
  cp -L "$path" "$OUT/lib/$(basename "$path")"
}
while IFS= read -r line; do
  case "$line" in
    *"=> /"*)
      path="${line#*=> }"
      path="${path%% (*}"
      case "$(basename "$path")" in
        libQt6*|libmysqlclient*|libpq.so*|libssl.so*|libcrypto.so*) copy_lib "$path" ;;
      esac
      ;;
  esac
done < <(ldd "$BIN")

PLUGIN="$(find /usr/lib /opt /usr/local -path '*/qt6/plugins/platforms/libqxcb.so' 2>/dev/null | head -1 || true)"
if [[ -n "$PLUGIN" ]]; then
  cp -L "$PLUGIN" "$OUT/plugins/platforms/"
  while IFS= read -r line; do
    case "$line" in
      *"=> /"*)
        path="${line#*=> }"
        path="${path%% (*}"
        case "$(basename "$path")" in
          libQt6*|libxcb-*|libxkbcommon*|libX* ) copy_lib "$path" ;;
        esac
        ;;
    esac
  done < <(ldd "$PLUGIN")
else
  echo "warning: libqxcb.so not found; target needs a Qt platform plugin" >&2
fi

cat > "$OUT/qt.conf" <<'EOF'
[Paths]
Plugins=plugins
Libraries=lib
EOF
cat > "$OUT/run.sh" <<'EOF'
#!/usr/bin/env sh
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export QT_PLUGIN_PATH="$DIR/plugins"
export QT_QPA_PLATFORM_PLUGIN_PATH="$DIR/plugins/platforms"
export LD_LIBRARY_PATH="$DIR/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$DIR/bin/migrator_gui" "$@"
EOF
chmod +x "$OUT/run.sh"
mkdir -p "$ROOT/release"
tar -C "$ROOT/release" -czf "$ROOT/release/$NAME.tar.gz" "$NAME"
echo "created: $ROOT/release/$NAME.tar.gz"
