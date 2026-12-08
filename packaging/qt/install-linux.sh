#!/usr/bin/env bash
set -euo pipefail
# Install the portable directory into the current user's XDG data dir.
SRC="${1:-release/Migrator-Qt-linux-x86_64}"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/migrator-qt"
[[ -x "$SRC/run.sh" ]] || { echo "usage: $0 <Migrator-Qt-linux-x86_64>" >&2; exit 1; }
rm -rf "$PREFIX"
mkdir -p "$PREFIX" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp -a "$SRC"/. "$PREFIX"/
cat > "$HOME/.local/bin/migrator-qt" <<EOF
#!/usr/bin/env sh
exec "$PREFIX/run.sh" "\$@"
EOF
chmod +x "$HOME/.local/bin/migrator-qt"
cat > "$HOME/.local/share/applications/migrator-qt.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Migrator Qt
Comment=Database migration with live pipeline visualization
Exec=$HOME/.local/bin/migrator-qt
Terminal=false
Categories=Development;Database;
EOF
echo "installed: $PREFIX"
echo "launcher:  $HOME/.local/bin/migrator-qt"
