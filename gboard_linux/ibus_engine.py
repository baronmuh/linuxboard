"""IBus engine adapter: the native Linux input-method front end.

All text insertion goes through IBus' CommitText / UpdatePreeditText /
UpdateLookupTable D-Bus interface.  There is no keyboard interception, no
synthetic keystrokes and no clipboard use.  The engine only reacts to key
events IBus routes to the active input context; in disabled, excluded,
password or terminal contexts it returns False so the application and the
user's keyboard layout behave exactly as without the assistant.
"""
from __future__ import annotations

import os
import sys
import time

import gi
gi.require_version("IBus", "1.0")
from gi.repository import IBus, Gio, GLib, GObject  # noqa: E402

from . import config, hotkeys, paths  # noqa: E402
from .apps import FocusedAppMonitor, app_excluded  # noqa: E402
from .engine import TypingSession  # noqa: E402
from .prediction import PredictionEngine  # noqa: E402
from .store import PersonalStore  # noqa: E402

# XKB dead keys -> (combining mark, spacing form, visual form)
DEAD_KEYS = {
    0xFE50: ("\u0300", "`", "`"), 0xFE51: ("\u0301", "\u00b4", "\u00b4"),
    0xFE52: ("\u0302", "^", "^"), 0xFE53: ("\u0303", "~", "~"),
    0xFE54: ("\u0304", "\u00af", "\u00af"), 0xFE55: ("\u0306", "\u02d8", "\u02d8"),
    0xFE56: ("\u0307", "\u02d9", "\u02d9"), 0xFE57: ("\u0308", "\u00a8", "\u00a8"),
    0xFE58: ("\u030a", "\u02da", "\u02da"), 0xFE59: ("\u030b", "\u02dd", "\u02dd"),
    0xFE5A: ("\u030c", "\u02c7", "\u02c7"), 0xFE5B: ("\u0327", "\u00b8", "\u00b8"),
    0xFE5C: ("\u0328", "\u02db", "\u02db"), 0xFE60: ("\u0323", ".", "."),
    0xFE61: ("\u0309", "\u02c0", "\u02c0"), 0xFE62: ("\u031b", "\u02bc", "\u02bc"),
    0xFE63: ("\u0335", "/", "/"), 0xFE64: ("\u0313", "\u02bc", "\u02bc"),
    0xFE65: ("\u0314", "\u02bd", "\u02bd"), 0xFE66: ("\u0300", "\u02cb", "\u02cb"),
    0xFE67: ("\u0325", "\u02da", "\u02da"), 0xFE68: ("\u0331", "_", "_"),
    0xFE69: ("\u032d", "^", "^"), 0xFE6A: ("\u0330", "~", "~"),
    0xFE6B: ("\u032e", "\u02d8", "\u02d8"), 0xFE6C: ("\u0324", "\u00a8", "\u00a8"),
    0xFE6D: ("\u0311", "\u02c7", "\u02c7"), 0xFE6E: ("\u0326", ",", ","),
}

# Keys that are modifiers or lock keys and must pass through untouched.
MODIFIER_KEYVALS = {
    0xFFE1, 0xFFE2, 0xFFE3, 0xFFE4, 0xFFE5, 0xFFE6, 0xFFE7, 0xFFE8, 0xFFE9, 0xFFEA,
    0xFFEB, 0xFFEC, 0xFFED, 0xFFEE, 0xFE01, 0xFE02, 0xFE03, 0xFE04, 0xFE05, 0xFE11,
    0xFE12, 0xFE13, 0xFF7E, 0xFF7F, 0xFFE1, 0xFF13, 0xFF14,
}

KEY_SPACE = {0x0020, 0xFF80, 0xFF89}  # space, KP_Space, KP_Tab? (KP_Tab handled separately)
KEY_TAB = 0xFF09
KEY_ISO_LEFT_TAB = 0xFE20
KEY_BACKSPACE = 0xFF08
KEY_RETURN = {0xFF0D, 0xFF8D}  # Return, KP_Enter
KEY_ESCAPE = 0xFF1B
KEY_UP = 0xFF52
KEY_DOWN = 0xFF54
KEY_LEFT = 0xFF51
KEY_RIGHT = 0xFF53


def purpose_name(purpose: int) -> str:
    table = {
        int(IBus.InputPurpose.FREE_FORM): "FREE_FORM",
        int(IBus.InputPurpose.ALPHA): "ALPHA",
        int(IBus.InputPurpose.DIGITS): "DIGITS",
        int(IBus.InputPurpose.NUMBER): "NUMBER",
        int(IBus.InputPurpose.PHONE): "PHONE",
        int(IBus.InputPurpose.URL): "URL",
        int(IBus.InputPurpose.EMAIL): "EMAIL",
        int(IBus.InputPurpose.NAME): "NAME",
        int(IBus.InputPurpose.PASSWORD): "PASSWORD",
        int(IBus.InputPurpose.PIN): "PIN",
        int(IBus.InputPurpose.TERMINAL): "TERMINAL",
    }
    return table.get(int(purpose), "FREE_FORM")


class GboardEngine(IBus.Engine):
    __gtype_name__ = "GboardEngine"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        try:
            sys.stderr.write("gboard: engine instance created\n"); sys.stderr.flush()
        except Exception:
            pass
        self.session: TypingSession | None = None
        self._store = None
        self._settings = None
        self._settings_cache = config.SettingsCache()
        self._monitor = FocusedAppMonitor(ttl=0.2)
        self._cursor_rect = (0, 0, 0, 0)
        self.panel = None
        self._lookup_native_visible = False
        # Key tokens whose press was consumed by the engine; their matching
        # release events are swallowed so toolkits do not reset the composition.
        # Keycodes (not keyvals) are stable when Shift is released first.
        self._consumed_keys: set[int] = set()
        self._last_exclusion_check = 0.0
        self._last_excluded = False
        self._sub = None
        self._wm = None
        try:
            self._init_core()
        except Exception as exc:  # graceful fallback: behave as if no engine
            self.session = None
            self._log(f"initialisation failed, pass-through enabled: {exc}")
            import traceback
            self._log(traceback.format_exc())

    # ------------------------------------------------------------- utilities
    @staticmethod
    def _log(msg: str) -> None:
        if os.environ.get("GBOARD_DEBUG"):
            try:
                with open(paths.run_dir() / "engine.log", "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
            except Exception:
                pass

    def _init_core(self) -> None:
        # Make sure a settings file exists so the monitor has something to watch.
        if not paths.settings_path().exists():
            config.save_settings(config.DEFAULTS)
        self._settings = self._settings_cache.get()
        self._store = PersonalStore()
        self.predict = PredictionEngine(self._store)
        self.session = TypingSession(self._store, self._settings, self.predict)
        self._init_panel()
        self._watch_settings()
        self._subscribe_signals()
        self._check_exclusion(force=True)
        self._apply_prune_history()
        GLib.timeout_add_seconds(1800, self._maintenance_tick)
        self._refresh_settings()
        GLib.idle_add(self._prewarm)

    def _init_panel(self) -> None:
        """Create the custom X11 suggestion overlay when appropriate.

        On Wayland arbitrary surfaces cannot be placed at the caret, so the
        native IBus candidate popup (always anchored above/below by the
        desktop's IBus panel) is used.  Any failure falls back to native.
        """
        mode = self._settings.get("panel", {}).get("mode", "auto") if self._settings else "auto"
        # Any mode change must release the previous overlay first; otherwise
        # switching from custom to native/Wayland leaves a stray window behind.
        if self.panel is not None:
            try:
                self.panel.close()
            except Exception:
                pass
            self.panel = None
        if mode == "native":
            return
        if os.environ.get("WAYLAND_DISPLAY"):
            return
        if not os.environ.get("DISPLAY"):
            return
        try:
            from .panel import SuggestionPanel
            self.panel = SuggestionPanel(on_click=self._on_panel_click)
        except Exception as exc:
            self.panel = None
            self._log(f"custom panel unavailable, using native IBus popup: {exc}")
            try:
                sys.stderr.write(f"gboard: custom panel unavailable: {exc}\n")
            except Exception:
                pass

    def _apply_prune_history(self) -> None:
        """Enforce the configured rollback-history retention window."""
        try:
            days = int((self._settings or {}).get("learning", {}).get("history_days", 30) or 0)
            if days > 0:
                self._store.prune_history(days)
        except Exception:
            pass

    def _maintenance_tick(self) -> bool:
        self._apply_prune_history()
        return True

    def _on_panel_click(self, index: int) -> None:
        if self.session is None:
            return
        try:
            self._refresh_gate()
            r = self.session.candidate_clicked(int(index))
            self._apply(r)
        except Exception as exc:
            self._log(f"panel click: {exc}")

    def _prewarm(self) -> bool:
        """Load base models for active languages in the background idle cycle."""
        try:
            for lang in self._settings.get("languages", ["en"]):
                self.predict.base(lang).prepare()
            self.predict.sync(self._settings)
        except Exception as exc:
            self._log(f"prewarm failed: {exc}")
        return False

    def _watch_settings(self) -> None:
        try:
            gfile = Gio.File.new_for_path(str(paths.settings_path()))
            self._wm = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._wm.connect("changed", self._on_settings_changed)
        except Exception as exc:
            self._log(f"settings monitor unavailable: {exc}")

    def _on_settings_changed(self, *args) -> None:
        GLib.idle_add(self._external_reload)

    def _subscribe_signals(self) -> None:
        """Listen for instant state changes from the tray/shortcut daemon."""
        try:
            from . import DBUS_NAME, DBUS_PATH
            self._sub = Gio.DBus.session.signal_subscribe(
                None, DBUS_NAME, "StateChanged", DBUS_PATH, None,
                Gio.DBusSignalFlags.NONE, self._on_daemon_signal)
        except Exception:
            self._sub = None

    def _on_daemon_signal(self, *args) -> None:
        GLib.idle_add(self._external_reload)

    def _external_reload(self) -> bool:
        try:
            self._settings_cache.invalidate()
            self._refresh_settings()
            self._check_exclusion(force=True)
            self._render(self.session.ui())
        except Exception as exc:
            self._log(f"external reload: {exc}")
        return False

    def _refresh_settings(self) -> None:
        s = self._settings_cache.get()
        if s is self._settings:
            return
        old_active = self.session.active
        old_panel_mode = self._settings.get("panel", {}).get("mode", "auto")
        old_history_days = self._settings.get("learning", {}).get("history_days", 30)
        self._settings = s
        self.session.update_settings(s)
        if s.get("learning", {}).get("history_days", 30) != old_history_days:
            self._apply_prune_history()
        if s.get("panel", {}).get("mode", "auto") != old_panel_mode:
            self._init_panel()
        if not self.session.active:
            # Commit nothing new; any in-progress composition is preserved as
            # plain text by deactivate().
            self.session.deactivate()
            c = self.session.take_abandon_commit()
            if c:
                self._commit(c)
            self._render(self.session.ui())
        elif not old_active and self.session.active:
            self._render(self.session.ui())

    def _check_exclusion(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_exclusion_check < 0.2:
            return
        self._last_exclusion_check = now
        ids = self._monitor.get(force=force)
        ex = app_excluded(self._settings, ids)
        if ex != self._last_excluded or force:
            self._last_excluded = ex
            old_active = self.session.active
            self.session.set_app_excluded(ex)
            c = self.session.take_abandon_commit()
            if c:
                self._commit(c)
            if old_active != self.session.active:
                self._render(self.session.ui())

    def _refresh_gate(self) -> None:
        self._refresh_settings()
        self._check_exclusion()
        c = self.session.take_abandon_commit()
        if c:
            self._commit(c)
            self._render(self.session.ui())

    # ------------------------------------------------------------ IBus calls
    def _commit(self, text: str) -> None:
        if not text:
            return
        try:
            self.commit_text(IBus.Text.new_from_string(text))
        except Exception as exc:
            self._log(f"commit_text failed: {exc}")

    def _apply(self, r: dict) -> bool:
        if os.environ.get("GBOARD_DEBUG"):
            self._log(f"apply consume={r.get('consume')} commit={r.get('commit')!r} "
                      f"delete_before={r.get('delete_before', 0)} "
                      f"preedit={r['ui'].get('preedit')!r} edit={r['ui'].get('editing_word')!r} "
                      f"sel={r['ui'].get('selected')} cands={[c.get('text') for c in r['ui'].get('candidates', [])]}")
        delete_before = int(r.get("delete_before") or 0)
        if delete_before:
            # In-place editing: remove the committed word before the caret so
            # the chosen replacement is inserted exactly once.
            self.delete_surrounding_text(-delete_before, delete_before)
        if r.get("commit"):
            self._commit(r["commit"])
        try:
            self.session.note_commit(r.get("commit") or "", delete_before)
        except Exception:
            pass
        self._render(r["ui"])
        self._last_key_result_time = time.monotonic()
        return bool(r.get("consume"))

    def _render(self, ui: dict) -> None:
        """Push the session UI to IBus' native preedit and candidate popup."""
        try:
            s = self._settings or {}
            preedit = ui.get("preedit", "")
            visible = bool(ui.get("preedit_visible")) and bool(preedit)
            suffix_len = int(ui.get("suffix_len", 0))
            if os.environ.get("GBOARD_DEBUG"):
                self._log(f"render preedit={preedit!r} visible={visible} suffix={suffix_len} candidates={len(ui.get('candidates', []))} lookup={ui.get('lookup_visible')}")
            # Preedit and lookup table are pushed on every state change.  Caching
            # across focus changes would leave a newly focused input context
            # without the current preedit/candidates.
            if visible:
                text = IBus.Text.new_from_string(preedit)
                data_len = len(preedit.encode("utf-8"))
                typed_chars = max(0, len(preedit) - suffix_len)
                typed_bytes = len(preedit[:typed_chars].encode("utf-8"))
                style = s.get("panel", {}).get("suffix_style", "underline")
                attr_t = IBus.AttrType.UNDERLINE
                if typed_bytes > 0:
                    if style == "color":
                        text.append_attribute(attr_t, IBus.AttrUnderline.NONE, 0, data_len)
                    else:
                        text.append_attribute(attr_t, IBus.AttrUnderline.NONE, 0, typed_bytes)
                if suffix_len > 0:
                    if style == "double":
                        text.append_attribute(attr_t, IBus.AttrUnderline.DOUBLE, typed_bytes, data_len)
                    elif style == "low":
                        text.append_attribute(attr_t, IBus.AttrUnderline.LOW, typed_bytes, data_len)
                    elif style == "color":
                        try:
                            color = int(str(s.get("panel", {}).get("suffix_color", "#7a7a7a")).lstrip("#"), 16)
                        except ValueError:
                            color = 0x7A7A7A
                        text.append_attribute(IBus.AttrType.FOREGROUND, color, typed_bytes, data_len)
                    else:
                        text.append_attribute(attr_t, IBus.AttrUnderline.SINGLE, typed_bytes, data_len)
                self.update_preedit_text(text, text.get_length(), True)
            else:
                self.update_preedit_text(IBus.Text.new_from_string(""), 0, False)
            cands = ui.get("candidates", []) if ui.get("lookup_visible") else []
            selection = bool(ui.get("selection"))
            selected = int(ui.get("selected", -1))
            if self.panel is not None:
                # Custom overlay positions itself above/below the caret and never
                # takes focus; the native lookup table stays hidden.
                self.panel.update(ui, s, self._cursor_rect)
                if self._lookup_native_visible:
                    self.hide_lookup_table()
                    self._lookup_native_visible = False
            else:
                if cands:
                    page = len(cands)
                    cursor = selected if selection and 0 <= selected < page else 0
                    table = IBus.LookupTable.new(page, cursor, bool(selection), False)
                    for c in cands:
                        table.append_candidate(IBus.Text.new_from_string(c.get("text", "")))
                    self.update_lookup_table(table, True)
                    self._lookup_native_visible = True
                else:
                    self.hide_lookup_table()
                    self._lookup_native_visible = False
        except Exception as exc:
            self._log(f"render failed: {exc}")

    # --------------------------------------------------------- key handling
    def _is_printable(self, keyval: int, state: int) -> str | None:
        if state & (int(IBus.ModifierType.CONTROL_MASK) | int(IBus.ModifierType.MOD4_MASK) | int(IBus.ModifierType.SUPER_MASK)):
            return None
        if state & int(IBus.ModifierType.MOD1_MASK) and not (state & int(IBus.ModifierType.MOD5_MASK)):
            return None
        u = IBus.keyval_to_unicode(keyval)
        if not u:
            return None
        # PyGObject's IBus override returns a one-character str.
        if isinstance(u, str):
            if len(u) != 1:
                return None
            ch = u
        else:
            try:
                ch = chr(int(u))
            except (ValueError, TypeError):
                return None
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            return None
        return ch

    @staticmethod
    def _key_token(keycode: int, keyval: int) -> int:
        keycode = int(keycode or 0)
        return keycode if keycode > 0 else -int(keyval or 0)

    def do_process_key_event(self, keyval, keycode, state):
        if self.session is None:
            return False
        state = int(state)
        keyval = int(keyval)
        token = self._key_token(keycode, keyval)
        # IBus forwards both press and release events.  Only releases of keys
        # whose press we actually consumed are swallowed; every other release
        # belongs to the application and must pass through untouched.
        if state & int(IBus.ModifierType.RELEASE_MASK):
            if token in self._consumed_keys:
                self._consumed_keys.discard(token)
                return True
            return False

        def finish(consume: bool) -> bool:
            consume = bool(consume)
            if consume:
                self._consumed_keys.add(token)
            else:
                self._consumed_keys.discard(token)
            return consume

        try:
            self._refresh_gate()
            if self._handle_shortcut(keyval, state):
                return finish(True)
            if keyval in MODIFIER_KEYVALS:
                return finish(False)
            # AltGr (Mod5) with a printable result is text, not a shortcut.
            ctrl_alt_super = int(IBus.ModifierType.CONTROL_MASK) | int(IBus.ModifierType.MOD1_MASK) \
                | int(IBus.ModifierType.MOD4_MASK) | int(IBus.ModifierType.SUPER_MASK) | int(IBus.ModifierType.META_MASK)
            printable = self._is_printable(keyval, state)
            if (state & ctrl_alt_super) and printable is None:
                return finish(self._apply(self.session.handle_other()))
            if keyval in DEAD_KEYS:
                combining, spacing, visual = DEAD_KEYS[keyval]
                return finish(self._apply(self.session.handle_dead(combining, spacing, visual)))
            if keyval in KEY_SPACE:
                return finish(self._apply(self.session.handle_space()))
            if keyval == KEY_TAB:
                return finish(self._apply(self.session.handle_tab()))
            if keyval == KEY_ISO_LEFT_TAB:
                if self.session.selection_mode:
                    return finish(self._apply(self.session.handle_arrow("up")))
                return finish(self._apply(self.session.handle_other()))
            if keyval == KEY_BACKSPACE:
                return finish(self._apply(self.session.handle_backspace()))
            if keyval in KEY_RETURN:
                return finish(self._apply(self.session.handle_enter()))
            if keyval == KEY_ESCAPE:
                return finish(self._apply(self.session.handle_escape()))
            if keyval == KEY_UP:
                return finish(self._apply(self.session.handle_arrow("up")))
            if keyval == KEY_DOWN:
                return finish(self._apply(self.session.handle_arrow("down")))
            if keyval == KEY_LEFT:
                return finish(self._apply(self.session.handle_arrow("left")))
            if keyval == KEY_RIGHT:
                return finish(self._apply(self.session.handle_arrow("right")))
            if printable is not None:
                return finish(self._apply(self.session.handle_char(printable)))
            return finish(self._apply(self.session.handle_other()))
        except Exception as exc:  # never break typing
            self._log(f"key error: {exc}")
            try:
                self.session._simple_reset_ui()
            except Exception:
                pass
            self._consumed_keys.discard(token)
            return False

    # --------------------------------------------------- global shortcuts
    def _handle_shortcut(self, keyval: int, state: int) -> bool:
        """Consume the configured toggle/private hotkeys and apply them.

        These chords are recognised in every focused application (the engine
        stays loaded while assistance is disabled, passing all other keys
        through untouched), which gives a real global shortcut on both X11 and
        Wayland without keyloggers or root privileges.
        """
        try:
            sc = (self._settings or {}).get("shortcuts", {})
            if not sc.get("enabled", True):
                return False
            pressed = set()
            if state & int(IBus.ModifierType.CONTROL_MASK):
                pressed.add("control")
            if state & int(IBus.ModifierType.MOD1_MASK):
                pressed.add("alt")
            if state & int(IBus.ModifierType.SHIFT_MASK):
                pressed.add("shift")
            if state & (int(IBus.ModifierType.MOD4_MASK) | int(IBus.ModifierType.SUPER_MASK)
                        | int(IBus.ModifierType.META_MASK)):
                pressed.add("super")
            keyname = ""
            char = None
            try:
                keyname = IBus.keyval_name(keyval) or ""
            except Exception:
                pass
            try:
                u = IBus.keyval_to_unicode(keyval)
                if isinstance(u, str):
                    char = u or None
                elif u:
                    char = chr(int(u))
            except Exception:
                pass
            for action in ("toggle", "private"):
                spec = sc.get(action)
                if not spec:
                    continue
                try:
                    parsed = hotkeys.parse(spec)
                except ValueError:
                    continue
                if hotkeys.matches(parsed, pressed, keyname, char):
                    self._global_action(action)
                    return True
        except Exception as exc:
            self._log(f"shortcut: {exc}")
        return False

    def _global_action(self, action: str) -> None:
        def mut(s):
            if action == "toggle":
                s["enabled"] = not bool(s.get("enabled", True))
            elif action == "private":
                s["private_mode"] = not bool(s.get("private_mode", False))
        new = config.update_settings(mut)
        self._settings_cache.invalidate()
        self._refresh_settings()
        # _refresh_settings only re-renders on active-state transitions; make
        # sure a private-mode change is reflected even when active stays True.
        self._render(self.session.ui())
        if os.environ.get("GBOARD_DEBUG"):
            self._log(f"shortcut {action}: enabled={new.get('enabled')} private={new.get('private_mode')}")

    # ------------------------------------------------------- IBus vfunc hooks
    def do_set_surrounding_text(self, text, cursor, anchor):
        if self.session is None:
            return
        try:
            self._refresh_settings()
            raw = text.get_text() if text is not None else ""
            commit = self.session.sync_surrounding(raw, int(cursor), int(anchor))
            if os.environ.get("GBOARD_DEBUG"):
                self._log(f"surrounding {raw!r} cursor={cursor} anchor={anchor} -> commit={commit!r} buffer={self.session.buffer!r}")
            if commit:
                self._commit(commit)
            self._render(self.session.ui())
        except Exception as exc:
            self._log(f"surrounding: {exc}")

    def do_set_content_type(self, purpose, hints):
        if self.session is None:
            return
        try:
            self._refresh_settings()
            pname = purpose_name(purpose)
            priv = bool(int(hints) & int(IBus.InputHints.PRIVATE))
            old_active = self.session.active
            self.session.set_content_type(pname, int(hints), priv)
            c = self.session.take_abandon_commit()
            if c:
                self._commit(c)
            if old_active != self.session.active:
                self._render(self.session.ui())
        except Exception as exc:
            self._log(f"content type: {exc}")

    def do_focus_in(self):
        if self.session is None:
            return
        try:
            self._external_reload()
        except Exception:
            pass
        try:
            # Ask the application for the text around the caret so that context
            # words and next-word predictions are correct even when the user
            # focuses a field that already contains a partially typed sentence.
            self.get_surrounding_text()
        except Exception:
            pass

    def do_focus_out(self):
        if self.session is None:
            return
        try:
            if os.environ.get("GBOARD_DEBUG"):
                self._log("focus_out enter")
            self._refresh_gate()
            commit = self.session.focus_out()
            if os.environ.get("GBOARD_DEBUG"):
                self._log(f"focus_out -> commit={commit!r}")
            if commit:
                self._commit(commit)
            self._render(self.session.ui())
        except Exception:
            pass

    def do_reset(self):
        if self.session is None:
            return
        try:
            # GTK 4.18's GtkText schedules an input-context reset after every
            # key event that the input method filters (the "im-update" signal).
            # That reset arrives a few milliseconds after our own preedit update
            # and must not destroy the composition in progress; genuine resets
            # (mouse click, caret jump, focus change) come later.
            sk = getattr(self, "_last_key_result_time", 0.0)
            if sk and (time.monotonic() - sk) < 0.12:
                # GTK calls Reset right after each key it let the IM handle
                # (GtkText's "im-update" flush).  The client has already cleared
                # its local preedit at that point, so push the still-active
                # composition again; otherwise the inline completion vanishes
                # until the next keystroke.
                if os.environ.get("GBOARD_DEBUG"):
                    self._log("post-key reset ignored")
                return
            self._refresh_gate()
            commit = self.session.reset()
            if os.environ.get("GBOARD_DEBUG"):
                self._log(f"reset -> commit={commit!r}")
            if commit:
                self._commit(commit)
            self._render(self.session.ui())
            try:
                # A real reset usually means the caret moved or a new widget
                # was clicked; refresh surrounding context after the client has
                # finished answering Reset (asking inside the callback itself
                # can be ignored by the daemon).
                GLib.timeout_add(30, self._ask_surrounding)
            except Exception:
                pass
        except Exception:
            pass

    def _ask_surrounding(self) -> bool:
        try:
            if self.session is not None:
                self.get_surrounding_text()
        except Exception:
            pass
        return False

    def do_disable(self):
        if self.session is None:
            return
        try:
            commit = self.session.focus_out()
            if commit:
                self._commit(commit)
            self._render(self.session.ui())
        except Exception:
            pass

    def do_enable(self):
        pass

    def do_set_cursor_location(self, x, y, w, h):
        self._cursor_rect = (int(x), int(y), int(w), int(h))
        if self.panel is not None and self.session is not None and self._settings is not None:
            try:
                ui = self.session.ui()
                if ui.get("lookup_visible"):
                    self.panel.update(ui, self._settings, self._cursor_rect)
            except Exception:
                pass

    def do_candidate_clicked(self, index, button=0, state=0):
        if self.session is None:
            return
        try:
            self._refresh_gate()
            return self._apply(self.session.candidate_clicked(int(index)))
        except Exception:
            return False


def main(argv=None) -> int:
    sys.stderr.write("gboard: engine process starting\n"); sys.stderr.flush()
    IBus.init()
    bus = IBus.Bus()
    if not bus.is_connected():
        sys.stderr.write("gboard-linux: cannot connect to the IBus bus\n")
        return 1
    loop = GLib.MainLoop()
    bus.connect("disconnected", lambda *a: loop.quit())
    factory = IBus.Factory.new(bus.get_connection())
    factory.add_engine("gboard", GObject.type_from_name("GboardEngine"))
    bus.request_name("org.freedesktop.IBus.Gboard", 0)
    # Keep Python references alive for the lifetime of the loop.
    _keepalive = (factory, bus)
    try:
        loop.run()
    finally:
        del _keepalive
    return 0


if __name__ == "__main__":
    sys.exit(main())
