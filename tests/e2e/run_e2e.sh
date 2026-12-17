#!/usr/bin/env bash
# Full end-to-end verification: real X server, real window manager, real dbus,
# real IBus daemon + panel, our engine and a real GTK4 client.
#   ./tests/e2e/run_e2e.sh [--keep]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
# Optional legacy French base fixture for the French E2E checks; production
# installs ship English only and learn other languages from imports.
export GBOARD_BASE_DIR="${GBOARD_BASE_DIR:-$ROOT/tests/fixtures}"
if [ -f /workspace/gboard/build/env.sh ]; then
  # Container development sysroot (provides GTK4, libadwaita, IBus, PyGObject).
  # shellcheck disable=SC1091
  source /workspace/gboard/build/env.sh
fi
if [ -n "${GBOARD_SYSROOT:-}" ] && [ -d "$GBOARD_SYSROOT/usr/lib/x86_64-linux-gnu/gtk-4.0" ]; then
  export GTK_PATH="$GBOARD_SYSROOT/usr/lib/x86_64-linux-gnu/gtk-4.0"
fi
# This container has no /usr/share/dbus-1/session.conf; use the minimal test
# config when present, otherwise dbus-run-session's normal --session default.
CONF=()
if [ -f /workspace/gboard/build/dbus_session.conf ]; then
  CONF=(--config-file=/workspace/gboard/build/dbus_session.conf)
fi
exec dbus-run-session "${CONF[@]}" -- /usr/bin/python3 tests/e2e/run_e2e.py "$@"
