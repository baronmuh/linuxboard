#!/usr/bin/env python3
"""Functional check of the X11 GTK3 suggestion panel (run under a display)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from gboard_linux.panel import SuggestionPanel  # noqa: E402

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ((" — " + detail) if detail else ""))


clicked = []
panel = SuggestionPanel(on_click=lambda i: clicked.append(i))
try:
    ui = {"lookup_visible": True, "candidates": [{"text": t} for t in
          ("development", "devil", "device", "developed", "develop")],
          "selection": False, "selected": -1}
    settings = {"panel": {"position": "above", "size": "normal"}}
    panel.update(ui, settings, (400, 260, 1, 18))
    g_normal = panel.last_geometry
    check("panel visible and positioned above caret", panel._visible and g_normal[1] + g_normal[3] <= 260,
          str(g_normal))
    classes = panel._buttons[0].get_style_context().list_classes()
    check("normal size style applied", "size-normal" in classes, str(classes))

    # same candidates, only size changes -> must rebuild/apply live
    panel.update(ui, {"panel": {"position": "above", "size": "compact"}}, (400, 260, 1, 18))
    classes2 = panel._buttons[0].get_style_context().list_classes()
    g_compact = panel.last_geometry
    check("size change applies without candidate change", "size-compact" in classes2 and "size-normal" not in classes2,
          str(classes2))
    check("compact panel is not wider than normal", g_compact[2] <= g_normal[2], f"{g_compact} vs {g_normal}")

    # selection highlight updates without rebuilding candidates
    ui_sel = dict(ui, selection=True, selected=2)
    panel.update(ui_sel, {"panel": {"position": "above", "size": "compact"}}, (400, 260, 1, 18))
    check("selection highlight applied", "selected" in panel._buttons[2].get_style_context().list_classes() and
          "selected" not in panel._buttons[0].get_style_context().list_classes())

    # click callback receives the clicked candidate index
    panel._buttons[1].emit("clicked")
    check("button click reports candidate index", clicked == [1], str(clicked))

    # panel follows a new caret position
    panel.update(ui, {"panel": {"position": "above", "size": "normal"}}, (640, 420, 1, 18))
    g_moved = panel.last_geometry
    check("panel follows cursor position", g_moved[0] != g_normal[0] or g_moved[1] != g_normal[1],
          f"{g_normal} -> {g_moved}")

    # hiding removes candidates
    panel.update({"lookup_visible": False, "candidates": []}, settings, (400, 260, 1, 18))
    check("panel hides with empty lookup", not panel._visible)
    provider = panel._provider
    panel.close()
    check("close removes CSS provider and marks closed", panel._closed and panel._provider is None)
    panel.close()  # idempotent
    panel.update(ui, settings, (400, 260, 1, 18))  # must be a no-op after close
    check("update after close is a safe no-op", not panel._visible)
finally:
    panel.close()

failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} panel checks passed")
sys.exit(1 if failed else 0)
