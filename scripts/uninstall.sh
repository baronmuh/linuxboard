#!/usr/bin/env bash
# Remove a user installation created by scripts/install.sh.
#
#   ./scripts/uninstall.sh [--prefix DIR]
#
# Default prefix: ~/.local  (the same default as install.sh).
# Personal data and settings under XDG directories are intentionally kept.
set -euo pipefail
PREFIX="${LINUXBOARD_INSTALL_PREFIX:-$HOME/.local}"
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    -h|--help) sed -n '1,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
if [ -d "$PREFIX/share/linuxboard/linuxboard" ]; then
  PYTHONPATH="$PREFIX/share/linuxboard${PYTHONPATH:+:$PYTHONPATH}" python3 -m linuxboard.migration --prefix "$PREFIX" || true
fi
rm -rf "$PREFIX/share/linuxboard"
rm -f "$PREFIX/bin/linuxboard"
rm -f "$PREFIX/share/ibus/component/linuxboard.xml"
echo "Removed LinuxBoard from $PREFIX (personal data and settings were kept)."
