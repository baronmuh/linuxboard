#!/usr/bin/env python3
"""GTK4 client used by the end-to-end IBus tests.

Uses real Gtk.Entry / Gtk.TextView widgets with the IBus GTK4 input module.
F5..F8 move focus between fields; Ctrl+Q quits.  The current text of every
field is mirrored to ``$GBOARD_E2E_OUT`` after each change so tests can verify
what the application actually received (not what the engine intended).
"""
import json
import os
import sys

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib, Gdk, Gio  # noqa: E402

OUT = os.environ.get("GBOARD_E2E_OUT", "/tmp/gboard_e2e_state.json")


class Client(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Gboard E2E Client")
        self.set_default_size(720, 460)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        self.set_child(box)

        def label(text):
            l = Gtk.Label(label=text, xalign=0)
            l.add_css_class("dim-label")
            box.append(l)

        label("Main field (F5) — type here")
        self.main = Gtk.Entry()
        self.main.set_placeholder_text("Type with the assistant…")
        self.main.connect("changed", lambda *a: self.dump())
        box.append(self.main)
        self._preedit_main = ""
        try:
            # GtkEntry renders embedded preedit inside its internal GtkText; the
            # signal lets the test mirror what is visibly shown to the user.
            self.main.get_first_child().connect("preedit-changed", self._on_preedit)
        except Exception as exc:
            print("preedit hook failed", exc, file=sys.stderr)

        label("Password field (F6) — assistance must be disabled")
        self.password = Gtk.Entry()
        self.password.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        self.password.set_visibility(False)
        self.password.connect("changed", lambda *a: self.dump())
        box.append(self.password)

        label("Terminal-purpose field (F7) — excluded by default")
        self.terminal = Gtk.Entry()
        self.terminal.set_input_purpose(Gtk.InputPurpose.TERMINAL)
        self.terminal.connect("changed", lambda *a: self.dump())
        box.append(self.terminal)

        label("Multi-line field (F8)")
        self.multiline = Gtk.TextView()
        self.multiline.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.multiline.get_buffer().connect("changed", lambda *a: self.dump())
        ml_scroll = Gtk.ScrolledWindow()
        ml_scroll.set_min_content_height(110)
        ml_scroll.set_child(self.multiline)
        box.append(ml_scroll)

        label("Status — Ctrl+Q quits")
        self.status = Gtk.Label(label="ready", xalign=0)
        box.append(self.status)

        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self.on_key)
        self.add_controller(key)
        self.connect("map", lambda *a: GLib.idle_add(self._focus_main))
        self.dump()
        # keep focus/active flags fresh even when no text changed
        GLib.timeout_add(200, self._periodic_dump)

    def _periodic_dump(self):
        self.dump()
        return True

    def _focus_main(self):
        self.main.grab_focus()
        return False          # one-shot: grab_focus() returns True, which would re-run an idle forever

    def _on_preedit(self, widget, text):
        self._preedit_main = text or ""
        self.dump()

    def dump(self):
        buf = self.multiline.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        data = {
            "main": self.main.get_text(),
            "preedit": self._preedit_main,
            "active": self.is_active(),
            "password": self.password.get_text(),
            "terminal": self.terminal.get_text(),
            "multiline": text,
            "focus": self.get_focus() and self.get_focus().get_name(),
        }
        try:
            tmp = OUT + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, OUT)
        except Exception as exc:
            print("dump failed", exc, file=sys.stderr)

    def on_key(self, controller, keyval, keycode, state):
        if keyval == Gdk.KEY_F5:
            self.main.grab_focus(); return True
        if keyval == Gdk.KEY_F6:
            self.password.grab_focus(); return True
        if keyval == Gdk.KEY_F7:
            self.terminal.grab_focus(); return True
        if keyval == Gdk.KEY_F8:
            self.multiline.grab_focus(); return True
        if keyval == Gdk.KEY_F9:
            self.main.set_text(""); self.password.set_text(""); self.terminal.set_text("")
            self.multiline.get_buffer().set_text(""); return True
        if keyval == Gdk.KEY_F10:
            self.status.set_text("status-ok"); return True
        if keyval == Gdk.KEY_q and (state & Gdk.ModifierType.CONTROL_MASK):
            self.get_application().quit(); return True
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="com.gboardlinux.E2EClient", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def do_activate(self):
        win = Client(self)
        win.present()


if __name__ == "__main__":
    App().run()
