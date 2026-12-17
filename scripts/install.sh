#!/usr/bin/env bash
# Install Gboard for Linux for the current user (no root required once the
# system GTK/IBus/PyGObject packages are present).
#
#   ./scripts/install.sh [--prefix DIR] [--no-component]
#
# Default prefix: ~/.local  (installs to ~/.local/share/gboard-linux,
# launcher ~/.local/bin/gboard, IBus component ~/.local/share/ibus/component).
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX="${GBOARD_INSTALL_PREFIX:-$HOME/.local}"
INSTALL_COMPONENT=1
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --no-component) INSTALL_COMPONENT=0; shift ;;
    -h|--help) sed -n '1,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
DEST="$PREFIX/share/gboard-linux"

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
mkdir -p "$DEST" "$PREFIX/bin"

rm -rf "$DEST/gboard_linux" "$DEST/ibus" "$DEST/scripts"
cp -R "$SRC/gboard_linux" "$DEST/gboard_linux"
cp -R "$SRC/ibus" "$DEST/ibus"
mkdir -p "$DEST/scripts"
cp "$SRC/scripts/gboard-engine-run" "$DEST/scripts/gboard-engine-run"
chmod +x "$DEST/scripts/gboard-engine-run"
cp "$SRC/README.md" "$DEST/README.md" 2>/dev/null || true
cp "$SRC/LICENSE" "$DEST/LICENSE" 2>/dev/null || true
find "$DEST" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "$DEST" -type f -name '*.pyc' -delete 2>/dev/null || true
if [ -d "$SRC/docs/screenshots" ]; then
  mkdir -p "$DEST/docs/screenshots"
  cp "$SRC/docs/screenshots/"*.png "$DEST/docs/screenshots/" 2>/dev/null || true
fi

# CLI / GUI launcher
cat > "$PREFIX/bin/gboard" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$DEST\${PYTHONPATH:+:\$PYTHONPATH}"
# Container development sysroot (harmless when absent).
if [ -z "\${GBOARD_SYSROOT:-}" ] && [ -f /workspace/gboard/build/env.sh ]; then
    # shellcheck disable=SC1091
    source /workspace/gboard/build/env.sh
fi
PY=/usr/bin/python3
if [ ! -x "\$PY" ] || ! "\$PY" -c 'import gi' >/dev/null 2>&1; then
    PY=python3
fi
exec "\$PY" -m gboard_linux.cli "\$@"
EOF
chmod +x "$PREFIX/bin/gboard"

if [ "$INSTALL_COMPONENT" = "1" ]; then
  mkdir -p "$PREFIX/share/ibus/component"
  sed "s|/workspace/gboard-linux/scripts/gboard-engine-run|$DEST/scripts/gboard-engine-run|g" \
      "$SRC/ibus/org.freedesktop.IBus.Gboard.xml" > "$PREFIX/share/ibus/component/gboard.xml"
  echo "IBus component installed: $PREFIX/share/ibus/component/gboard.xml"
fi

echo "Gboard for Linux installed in $DEST"
echo "Launcher: $PREFIX/bin/gboard"
case ":$PATH:" in
  *":$PREFIX/bin:"*) ;;
  *) echo "Add $PREFIX/bin to your PATH, or run $PREFIX/bin/gboard directly." ;;
esac
cat <<'EOT'

Next steps:
  1. Restart IBus so it discovers the new engine:  ibus restart
     (or log out and back in; on minimal setups: ibus-daemon -drx)
  2. Start the engine:      ibus engine gboard
     or choose "Gboard Assistant" in IBus preferences and add it to your input sources.
  3. Open settings:         gboard gui
  4. Optional tray at login: gboard autostart

System packages needed on Debian/Ubuntu (install once with your package manager):
  python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1
  gir1.2-pango-1.0 gir1.2-ibus-1.0 ibus ibus-gtk4 fonts-cantarell
Fedora: python3-gobject gtk4 libadwaita ibus ibus-gtk4
EOT
