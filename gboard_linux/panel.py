"""Lightweight floating suggestion panel for X11 desktops.

Rendered by GTK 3 as an override-redirect popup window (no frame, never takes
focus, does not appear in the task switcher).  The engine positions it using
the caret rectangle reported through IBus' SetCursorLocation call.  On Wayland
an application cannot position arbitrary surfaces at the caret, so the engine
uses the native IBus candidate popup there instead; this class is only loaded
on X11.

Configuration (settings["panel"]):
    mode        auto | custom | native     (auto = custom on X11)
    size        compact | normal | large
    position    above | below              (default above the cursor)
"""
from __future__ import annotations

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk  # noqa: E402

_CSS = """
#gboard-panel {
    background-color: @theme_bg_color;
    border: 1px solid @borders;
    padding: 3px;
}
#gboard-panel button {
    padding: 5px 12px;
    min-height: 0;
    min-width: 0;
    background-image: none;
    background-color: transparent;
    border: 1px solid transparent;
    box-shadow: none;
    text-shadow: none;
    -gtk-icon-shadow: none;
    color: @theme_fg_color;
    font-weight: normal;
}
#gboard-panel button:hover {
    background-color: alpha(@theme_fg_color, 0.10);
}
#gboard-panel button.selected {
    background-color: @theme_selected_bg_color;
    color: @theme_selected_fg_color;
    border-color: @theme_selected_bg_color;
}
#gboard-panel button.size-compact { font-size: 9pt; }
#gboard-panel button.size-normal  { font-size: 11pt; }
#gboard-panel button.size-large   { font-size: 13pt; }
"""


class SuggestionPanel:
    def __init__(self, on_click=None):
        self.on_click = on_click
        self._css_installed = False
        self._provider = None
        self._closed = False
        ok, _argv = Gtk.init_check([])
        if not ok:
            raise RuntimeError("GTK could not connect to a display")
        self._candidates_sig = None
        self._visible = False
        self._buttons: list[Gtk.Button] = []
        self.win = Gtk.Window(type=Gtk.WindowType.POPUP)
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.win.set_accept_focus(False)
        self.win.set_focus_on_map(False)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_app_paintable(True)
        self.win.connect("delete-event", lambda *a: True)
        self.box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        self.box.set_name("gboard-panel")
        self.win.add(self.box)
        self.win.realize()
        self._install_css()
        self.win.hide()
        self.last_geometry = (0, 0, 0, 0)

    # ------------------------------------------------------------------ CSS
    def _install_css(self):
        if self._css_installed:
            return
        try:
            screen = Gdk.Screen.get_default()
            provider = Gtk.CssProvider()
            provider.load_from_data(_CSS.encode("utf-8"))
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self._provider = provider
            self._css_installed = True
        except Exception:
            pass

    # -------------------------------------------------------------- geometry
    def _screen_geometry(self, x, y):
        try:
            display = Gdk.Display.get_default()
            monitor = display.get_monitor_at_point(int(x), int(y))
            geo = monitor.get_geometry()
            return geo.x, geo.y, geo.width, geo.height, geo.scale_factor or 1
        except Exception:
            screen = Gdk.Screen.get_default()
            return 0, 0, screen.get_width(), screen.get_height(), 1

    # ---------------------------------------------------------------- update
    def update(self, ui: dict, settings: dict, cursor_rect, force_hide: bool = False):
        """Show/move the panel to reflect ``ui``.  Called from the engine."""
        if self._closed:
            return
        cands = ui.get("candidates", []) if ui.get("lookup_visible") and not force_hide else []
        if not cands:
            if self._visible:
                self.win.hide()
                self._visible = False
            self._candidates_sig = None
            return
        selection = bool(ui.get("selection"))
        selected = int(ui.get("selected", -1)) if selection else -1
        p = settings.get("panel", {})
        size = p.get("size", "normal")
        if size not in ("compact", "normal", "large"):
            size = "normal"
        sig = (tuple(c.get("text", "") for c in cands), selected if selection else -1, size)
        if sig != self._candidates_sig or not self._buttons:
            for child in list(self.box.get_children()):
                self.box.remove(child)
            self._buttons = []
            for i, c in enumerate(cands):
                btn = Gtk.Button(label=c.get("text", ""))
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.set_can_focus(False)
                btn.set_focus_on_click(False)
                ctx = btn.get_style_context()
                ctx.add_class("cand")
                ctx.add_class("size-" + size)
                btn.connect("clicked", self._on_button_clicked, i)
                self.box.pack_start(btn, False, False, 0)
                self._buttons.append(btn)
            self._candidates_sig = sig
        # selection highlight
        for i, btn in enumerate(self._buttons):
            ctx = btn.get_style_context()
            if i == selected:
                ctx.add_class("selected")
            else:
                ctx.remove_class("selected")
        try:
            self.win.show_all()
        except Exception:
            pass
        # natural size
        try:
            min_size, nat_size = self.box.get_preferred_size()
            w, h = nat_size.width, nat_size.height
        except Exception:
            w, h = 250, 32
        w = max(40, w)
        h = max(24, h)
        cx, cy, cw, ch = self._cursor_rect_values(cursor_rect)
        mx, my, mw, mh, _scale = self._screen_geometry(cx, cy)
        gap = 4
        above = p.get("position", "above") == "above"
        if above:
            x = cx
            y = cy - h - gap
            if y < my + 2:
                y = cy + max(ch, 16) + gap
        else:
            x = cx
            y = cy + max(ch, 16) + gap
            if y + h > my + mh - 2:
                y = cy - h - gap
        # keep inside the monitor and prefer aligning the left edge to the caret
        if x + w > mx + mw - 4:
            x = mx + mw - w - 4
        if x < mx + 4:
            x = mx + 4
        if y < my + 2:
            y = my + 2
        if y + h > my + mh - 2:
            y = my + mh - h - 2
        try:
            self.win.resize(int(w), int(h))
            self.win.move(int(x), int(y))
            if not self._visible:
                self.win.show()
            self._visible = True
            self.last_geometry = (int(x), int(y), int(w), int(h), int(cx), int(cy), int(cw), int(ch))
        except Exception:
            pass

    @staticmethod
    def _cursor_rect_values(cursor_rect):
        if not cursor_rect:
            return 0, 0, 0, 0
        vals = list(cursor_rect) + [0, 0, 0, 0]
        return int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3])

    def hide(self):
        if self._visible and not self._closed:
            try:
                self.win.hide()
            except Exception:
                pass
            self._visible = False
        self._candidates_sig = None

    def close(self):
        """Destroy the window and remove the CSS provider installed for it."""
        if self._closed:
            return
        try:
            if self._provider is not None:
                screen = Gdk.Screen.get_default()
                if screen is not None:
                    Gtk.StyleContext.remove_provider_for_screen(screen, self._provider)
        except Exception:
            pass
        self._provider = None
        self._css_installed = False
        try:
            self.win.destroy()
        except Exception:
            pass
        self._closed = True
        self._visible = False
        self._buttons = []

    def _on_button_clicked(self, button, index):
        if self.on_click is not None:
            try:
                self.on_click(int(index))
            except Exception:
                pass
