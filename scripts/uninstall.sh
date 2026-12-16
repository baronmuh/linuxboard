#!/usr/bin/env bash
# Remove a user installation created by scripts/install.sh.
#
#   ./scripts/uninstall.sh [--prefix DIR]
#
# Default prefix: ~/.local  (the same default as install.sh).
# Personal data and settings under XDG directories are intentionally kept.
set -euo pipefail
PREFIX="${GBOARD_INSTALL_PREFIX:-$HOME/.local}"
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    -h|--help) sed -n '1,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
rm -rf "$PREFIX/share/gboard-linux"
rm -f "$PREFIX/bin/gboard"
rm -f "$PREFIX/share/ibus/component/gboard.xml"
echo "Removed Gboard for Linux from $PREFIX (personal data and settings were kept)."
