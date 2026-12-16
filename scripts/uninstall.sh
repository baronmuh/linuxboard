#!/usr/bin/env bash
# Remove a user installation created by scripts/install.sh.
set -euo pipefail
PREFIX="${GBOARD_INSTALL_PREFIX:-$HOME/.local}"
rm -rf "$PREFIX/share/gboard-linux"
rm -f "$PREFIX/bin/gboard"
rm -f "$PREFIX/share/ibus/component/gboard.xml"
# Personal data is intentionally kept under ~/.local/share/gboard-linux-userdata?
# (Personal data lives in XDG data dir gboard-linux, separate from the install.)
echo "Removed Gboard for Linux from $PREFIX (personal data and settings were kept)."
