#!/usr/bin/env python3
"""Functional check of the tray indicator menu/toggle logic (needs a display)."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
home = tempfile.mkdtemp(prefix="gbtray-")
os.environ["LINUXBOARD_HOME"] = home
os.environ.setdefault("GSETTINGS_BACKEND", "keyfile")

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from linuxboard import config, tray as tray_mod  # noqa: E402

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ((" — " + detail) if detail else ""))


def pump(n=5):
    for _ in range(n):
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.02)


ok, _ = Gtk.init_check([])
assert ok, "no display"
t = tray_mod.Tray()
try:
    pump(3)
    check("tray starts enabled and visible", t.item_enabled.get_active() and t.icon.get_visible())
    check("tray tooltip indicates active state", "on" in (t.icon.get_tooltip_text() or "").lower(), t.icon.get_tooltip_text() or "")

    t.item_enabled.set_active(False)
    pump(3)
    check("menu switch disables assistant", config.load_settings()["enabled"] is False)
    check("disabled state changes icon/tooltip", "off" in (t.icon.get_tooltip_text() or "").lower(), t.icon.get_tooltip_text() or "")

    t.icon.emit("activate")
    pump(3)
    check("icon click toggles assistant back on", config.load_settings()["enabled"] is True)

    t.item_private.set_active(True)
    pump(3)
    check("menu switch enables private mode", config.load_settings()["private_mode"] is True)
    check("private-mode tooltip explains predictions on/learning off", "private" in (t.icon.get_tooltip_text() or "").lower())
    t.item_private.set_active(False)
    pump(3)

    # tray-enabled setting hides icon without disabling assistant
    config.update_settings(lambda s: s["tray"].__setitem__("enabled", False))
    t._settings_cache.invalidate()
    t._poll()
    pump(2)
    check("tray.enabled=false hides icon only", not t.icon.get_visible() and config.load_settings()["enabled"] is True)
    config.update_settings(lambda s: s["tray"].__setitem__("enabled", True))
    t._settings_cache.invalidate()
    t._poll()
    pump(2)
    check("tray icon returns when enabled", t.icon.get_visible())

    # polling an unchanged settings file must use the mtime cache, not re-read/parse JSON
    calls = {"n": 0}
    orig_load = config.load_settings
    def counting_load(*a, **kw):
        calls["n"] += 1
        return orig_load(*a, **kw)
    config.load_settings = counting_load
    try:
        for _ in range(5):
            t._poll()
        pump(2)
    finally:
        config.load_settings = orig_load
    check("unchanged settings polling does not re-parse JSON", calls["n"] == 0, f"load_settings calls={calls['n']}")

    # external settings change (e.g. CLI/engine shortcut) still appears
    config.update_settings(lambda s: s.__setitem__("enabled", False))
    t._poll()
    pump(2)
    check("external settings change picked up on next poll", t.item_enabled.get_active() is False)
finally:
    t.menu.destroy()
    shutil.rmtree(home, ignore_errors=True)

failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} tray checks passed")
sys.exit(1 if failed else 0)
