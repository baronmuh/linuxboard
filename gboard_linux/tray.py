"""System tray indicator (X11 / StatusIcon-compatible panels).

Shows whether the assistant is active, lets the user toggle it or private mode,
forget recent learning, and open the configuration application.  On desktops
without a system tray (stock GNOME Shell) the panel icon is simply not shown;
the configuration app and global shortcuts remain available.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, GdkPixbuf  # noqa: E402

from . import config  # noqa: E402


def _open_gui():
    exe = shutil.which("gboard")
    cmd = [exe, "gui"] if exe else [sys.executable, "-m", "gboard_linux.cli", "gui"]
    try:
        subprocess.Popen(cmd, start_new_session=True)
    except Exception:
        pass


def _forget_async(seconds: int):
    def work():
        try:
            from .store import PersonalStore
            st = PersonalStore()
            try:
                st.forget_recent(seconds=seconds)
            finally:
                st.close()
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


class Tray:
    def __init__(self):
        self.menu = Gtk.Menu()
        self.item_enabled = Gtk.CheckMenuItem(label="Assistant enabled")
        self.item_private = Gtk.CheckMenuItem(label="Private typing mode")
        self.item_enabled.connect("toggled", self.on_enabled)
        self.item_private.connect("toggled", self.on_private)
        self.menu.append(self.item_enabled)
        self.menu.append(self.item_private)
        self.menu.append(Gtk.SeparatorMenuItem())

        forget = Gtk.MenuItem(label="Forget recent learning")
        sub = Gtk.Menu()
        for label, secs in (("Last 5 minutes", 300), ("Last 15 minutes", 900),
                            ("Last 30 minutes", 1800), ("Last 60 minutes", 3600)):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _w, s=secs: _forget_async(s))
            sub.append(it)
        forget.set_submenu(sub)
        self.menu.append(forget)

        settings = Gtk.MenuItem(label="Settings…")
        settings.connect("activate", lambda *a: _open_gui())
        self.menu.append(settings)
        self.menu.append(Gtk.SeparatorMenuItem())
        quit_it = Gtk.MenuItem(label="Quit indicator")
        quit_it.connect("activate", lambda *a: Gtk.main_quit())
        self.menu.append(quit_it)
        self.menu.show_all()

        self.icon = Gtk.StatusIcon()
        self.icon.connect("activate", self.on_activate)
        self.icon.connect("popup-menu", self.on_popup_menu)
        self._loading = False
        self._pix = {}
        self._last_state = None
        self._settings_cache = config.SettingsCache()
        self.refresh()
        GLib.timeout_add(600, self._poll)

    def _pixbufs(self):
        if self._pix:
            return self._pix
        theme = Gtk.IconTheme.get_default()
        on = off = None
        try:
            info = theme.lookup_icon("input-keyboard", 22, 0)
            if info:
                path = info.get_filename()
                on = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 22, 22)
                off = on.copy()
                off.saturate_and_pixelate(off, 0.0, False)
                off = off.composite_color_simple(22, 22, GdkPixbuf.InterpType.BILINEAR, 90, 22, 0, 0)
        except Exception:
            pass
        self._pix = {"on": on, "off": off}
        return self._pix

    def refresh(self):
        s = self._settings_cache.get()
        self._loading = True
        self.item_enabled.set_active(bool(s.get("enabled", True)))
        self.item_private.set_active(bool(s.get("private_mode", False)))
        self._loading = False
        tray_on = bool(s.get("tray", {}).get("enabled", True))
        state = (bool(s.get("enabled", True)), bool(s.get("private_mode", False)), tray_on)
        if state == self._last_state:
            return
        self._last_state = state
        on, priv, tray_on = state
        tip = "Gboard: private mode (predictions on, learning off)" if on and priv else (
            "Gboard: typing assistant on" if on else "Gboard: typing assistant off")
        self.icon.set_tooltip_text(tip)
        pix = self._pixbufs()
        if pix.get("off") is not None:
            self.icon.set_from_pixbuf(pix["on"] if on else pix["off"])
        else:
            self.icon.set_from_icon_name("input-keyboard")
        self.icon.set_visible(tray_on)

    def _poll(self):
        try:
            self.refresh()
        except Exception:
            pass
        return True

    def on_enabled(self, item):
        if self._loading:
            return
        val = item.get_active()
        config.update_settings(lambda s: s.__setitem__("enabled", bool(val)))
        self._settings_cache.invalidate()
        self._poll()

    def on_private(self, item):
        if self._loading:
            return
        val = item.get_active()
        config.update_settings(lambda s: s.__setitem__("private_mode", bool(val)))
        self._settings_cache.invalidate()
        self._poll()

    def on_activate(self, _icon):
        config.update_settings(lambda s: s.__setitem__("enabled", not bool(s.get("enabled", True))))
        self._settings_cache.invalidate()
        self._poll()

    def on_popup_menu(self, icon, button, activate_time):
        self.menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, activate_time)


def main(argv=None) -> int:
    ok, _argv = Gtk.init_check(sys.argv if argv is None else [sys.argv[0], *argv])
    if not ok:
        sys.stderr.write("gboard tray: cannot connect to display\n")
        return 1
    tray = Tray()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
