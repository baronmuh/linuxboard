#!/usr/bin/env bash
# Install LinuxBoard for the current user (no root required once the
# system GTK/IBus/PyGObject packages are present).
#
#   ./scripts/install.sh [--prefix DIR] [--no-component]
#
# Default prefix: ~/.local  (installs to ~/.local/share/linuxboard,
# launcher ~/.local/bin/linuxboard, IBus component ~/.local/share/ibus/component).
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX="${LINUXBOARD_INSTALL_PREFIX:-$HOME/.local}"
INSTALL_COMPONENT=1
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --no-component) INSTALL_COMPONENT=0; shift ;;
    -h|--help) sed -n '1,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
DEST="$PREFIX/share/linuxboard"

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
mkdir -p "$DEST" "$PREFIX/bin"

rm -rf "$DEST/linuxboard" "$DEST/ibus" "$DEST/scripts"
cp -R "$SRC/linuxboard" "$DEST/linuxboard"
cp -R "$SRC/ibus" "$DEST/ibus"
mkdir -p "$DEST/scripts"
cp "$SRC/scripts/linuxboard-engine-run" "$DEST/scripts/linuxboard-engine-run"
chmod +x "$DEST/scripts/linuxboard-engine-run"
cp "$SRC/README.md" "$DEST/README.md" 2>/dev/null || true
cp "$SRC/LICENSE" "$DEST/LICENSE" 2>/dev/null || true
find "$DEST" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "$DEST" -type f -name '*.pyc' -delete 2>/dev/null || true
if [ -d "$SRC/docs/screenshots" ]; then
  mkdir -p "$DEST/docs/screenshots"
  cp "$SRC/docs/screenshots/"*.png "$DEST/docs/screenshots/" 2>/dev/null || true
fi

# CLI / GUI launcher
cat > "$PREFIX/bin/linuxboard" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="$DEST\${PYTHONPATH:+:\$PYTHONPATH}"
# Container development sysroot (harmless when absent).
if [ -z "\${LINUXBOARD_SYSROOT:-}" ] && [ -f /workspace/linuxboard_env.sh ]; then
    # shellcheck disable=SC1091
    source /workspace/linuxboard_env.sh
fi
PY=/usr/bin/python3
if [ ! -x "\$PY" ] || ! "\$PY" -c 'import gi' >/dev/null 2>&1; then
    PY=python3
fi
exec "\$PY" -c 'import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module("linuxboard.cli", run_name="__main__", alter_sys=True)' "$DEST" "\$@"
EOF
chmod +x "$PREFIX/bin/linuxboard"

if [ "$INSTALL_COMPONENT" = "1" ]; then
  mkdir -p "$PREFIX/share/ibus/component"
  sed "s|/workspace/linuxboard/scripts/linuxboard-engine-run|$DEST/scripts/linuxboard-engine-run|g" \
      "$SRC/ibus/org.freedesktop.IBus.LinuxBoard.xml" > "$PREFIX/share/ibus/component/linuxboard.xml"
  echo "IBus component installed: $PREFIX/share/ibus/component/linuxboard.xml"
fi

if [ -d "$DEST/linuxboard" ]; then
  PYTHONPATH="$DEST${PYTHONPATH:+:$PYTHONPATH}" python3 -m linuxboard.migration --prefix "$PREFIX" || true
fi

echo "LinuxBoard installed in $DEST"
echo "Launcher: $PREFIX/bin/linuxboard"
case ":$PATH:" in
  *":$PREFIX/bin:"*) ;;
  *) echo "Add $PREFIX/bin to your PATH, or run $PREFIX/bin/linuxboard directly." ;;
esac
cat <<'EOT'

Next steps:
  1. Restart IBus so it discovers the new engine:  ibus restart
     (or log out and back in; on minimal setups: ibus-daemon -drx)
  2. Start the engine:      ibus engine linuxboard
     or choose "LinuxBoard Assistant" in IBus preferences and add it to your input sources.
  3. Open settings:         linuxboard gui
  4. Optional tray at login: linuxboard autostart

System packages needed on Debian/Ubuntu (install once with your package manager):
  python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-gtk-3.0 gir1.2-adw-1
  gir1.2-pango-1.0 gir1.2-ibus-1.0 ibus ibus-gtk4 fonts-cantarell
Fedora: python3-gobject gtk4 gtk3 libadwaita ibus ibus-gtk4
EOT
