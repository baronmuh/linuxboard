#!/usr/bin/env python3
"""Real-X11 functional check for focused-application detection (Xvfb + openbox).

Run: xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from linuxboard.apps import (  # noqa: E402
    FocusedAppMonitor, app_excluded, x11_active_window, x11_interface_info, x11_window_apps,
)

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ((" — " + detail) if detail else ""))


ob = subprocess.Popen(["openbox", "--sm-disable"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
client = None
try:
    time.sleep(0.7)
    env = dict(os.environ, LINUXBOARD_E2E_OUT="/tmp/gb_apps_state.json")
    client = subprocess.Popen(["/usr/bin/python3", str(ROOT / "tests/e2e/gtk_client.py")],
                              cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wid = None
    for _ in range(60):
        out = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "LinuxBoard E2E Client"],
                             capture_output=True, text=True).stdout.strip()
        if out:
            wid = int(out.splitlines()[-1])
            break
        time.sleep(0.1)
    time.sleep(0.8)
    check("GTK test window mapped", wid is not None)
    info = subprocess.run(["xwininfo", "-id", hex(wid), "-tree"], capture_output=True, text=True).stdout
    m = re.search(r"Parent window id:\s*(0x[0-9a-f]+)", info)
    parent = int(m.group(1), 16) if m else None

    active = x11_active_window()
    check("active window detected via EWMH", active == wid, f"{active} vs {wid}")
    ids_active = x11_window_apps()
    ids_client = x11_window_apps(wid)
    check("client identifiers include WM_CLASS/process", bool(ids_client) and "python3" in ids_client, str(ids_client))
    check("focused app identifier lookup works", bool(ids_active) and "python3" in ids_active, str(ids_active))
    if parent is not None:
        ids_parent = x11_window_apps(parent)
        check("WM reparenting frame resolves to client app identifiers", ids_parent == ids_client,
              f"frame {hex(parent)} -> {ids_parent}")
    else:
        check("WM reparenting frame present", False, "no parent frame from openbox")

    s_black = {"exclusions": {"mode": "blacklist", "apps": ["python3"]}}
    s_white = {"exclusions": {"mode": "whitelist", "apps": ["org.gnome.TextEditor"]}}
    check("blacklist excludes detected app", app_excluded(s_black, ids_active))
    check("whitelist fails closed for detected app", app_excluded(s_white, ids_active))

    # Native OS interface detection uses real EWMH window types, not app-name lists.
    subprocess.run(["xprop", "-id", str(wid), "-f", "_NET_WM_WINDOW_TYPE", "32a", "-set",
                    "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DOCK"],
                   capture_output=True, text=True)
    info = x11_interface_info(wid)
    check("EWMH dock/panel window classified as native interface",
          bool(info and "dock" in info.get("window_types", set())), str(info))
    from linuxboard import config
    native_settings = config.validate({})
    check("native window type excluded by default",
          app_excluded(native_settings, ids_active,
                       {"native_reason": "window_type", "ids": ids_active}))
    override = config.validate({"exclusions": {"native_overrides": ["python3"]}})
    check("non-sensitive native interface override is honoured",
          not app_excluded(override, ids_active,
                           {"native_reason": "window_type", "ids": ids_active}))
    subprocess.run(["xprop", "-id", str(wid), "-f", "_NET_WM_WINDOW_TYPE", "32a", "-set",
                    "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_NORMAL"],
                   capture_output=True, text=True)

    # Invalid/stale window ids must return None, never kill the process via Xlib errors.
    check("stale window id handled safely", x11_window_apps(0x7FFFFFF) is None)
    mon = FocusedAppMonitor(ttl=5.0)
    check("monitor caches and reports identifiers", mon.get(force=True) is not None)
finally:
    if client is not None:
        client.terminate()
    ob.terminate()

failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} focused-app checks passed")
sys.exit(1 if failed else 0)
