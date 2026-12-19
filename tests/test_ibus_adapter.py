"""Adapter-level tests for the IBus engine without a running IBus daemon.

Calls the real ``LinuxBoardEngine.do_process_key_event`` / ``do_reset`` methods on a
lightweight fake engine object so key-release bookkeeping and reset handling are
tested deterministically.  Full integration is covered by tests/e2e/run_e2e.sh.
"""
from __future__ import annotations

import os
import time
import unittest
from unittest import mock

import gi
gi.require_version("IBus", "1.0")
from gi.repository import IBus  # noqa: E402

from linuxboard.ibus_engine import LinuxBoardEngine  # noqa: E402

REL = int(IBus.ModifierType.RELEASE_MASK)
CTRL = int(IBus.ModifierType.CONTROL_MASK)
ALT = int(IBus.ModifierType.MOD1_MASK)
SHIFT = int(IBus.ModifierType.SHIFT_MASK)


class FakeSession:
    active = True
    buffer = ""
    selection_mode = False
    candidates = [{"text": "development"}]
    purpose = "FREE_FORM"

    def __init__(self):
        self.reset_calls = 0
        self.other_calls = 0
        self.char_calls = 0

    def ui(self):
        return {"preedit": "", "preedit_visible": False, "suffix_len": 0, "candidates": [],
                "lookup_visible": False, "selection": False, "selected": -1,
                "buffer": "", "context": [], "sentence_start": False}

    def handle_other(self):
        self.other_calls += 1
        return {"consume": False, "commit": None, "ui": self.ui()}

    def handle_char(self, ch):
        self.char_calls += 1
        return {"consume": True, "commit": None, "ui": self.ui()}

    def reset(self):
        self.reset_calls += 1
        return None

    def _simple_reset_ui(self):
        pass

    def focus_out(self):
        self.reset_calls += 1
        return None


class FakeEngine:
    def __init__(self, shortcut=False):
        self.session = FakeSession()
        self._consumed_keys: set[int] = set()
        self._shortcut = shortcut
        self.renders = 0
        self.commits = []
        self._last_key_result_time = 0.0

    def _refresh_gate(self):
        pass

    def _handle_shortcut(self, keyval, state):
        return self._shortcut

    @staticmethod
    def _is_printable(keyval, state):
        return chr(keyval) if 0x20 <= keyval < 0x7F else None

    def _apply(self, r):
        if r.get("commit"):
            self.commits.append(r["commit"])
        self.renders += 1
        self._last_key_result_time = time.monotonic()
        return bool(r.get("consume"))

    def _render(self, ui):
        self.renders += 1

    def _commit(self, text):
        self.commits.append(text)

    def _log(self, msg):
        pass

    _key_token = staticmethod(LinuxBoardEngine._key_token)

    def _ask_surrounding(self):
        return False


class EngineLifecycleTests(unittest.TestCase):
    def test_idle_prewarm_prepares_primary_personal_indexes_for_word_languages(self):
        engine = FakeEngine()
        engine._prewarm_source_id = 11
        engine._settings = {"languages": ["en", "fr"], "primary_language": "fr"}
        engine.predict = mock.Mock()
        engine.predict.language_mode.return_value = "word"
        engine.predict.base.return_value.total_freq = 0
        engine._store = mock.Mock()
        self.assertFalse(LinuxBoardEngine._prewarm(engine))
        engine._store._personal_lexicon.assert_called_once_with("fr")
        engine._store._personal_spelling_model.assert_called_once_with("fr")
        self.assertEqual(engine._prewarm_source_id, 0)

    def test_destroy_releases_timers_monitors_subscription_and_models_once(self):
        engine = FakeEngine()
        engine._maintenance_source_id = 101
        engine._prewarm_source_id = 102
        engine._wm = mock.Mock()
        engine._signal_connection = mock.Mock()
        engine._sub = 44
        engine.panel = mock.Mock()
        engine.predict = mock.Mock()
        engine._store = mock.Mock()
        resources = engine._wm, engine._signal_connection, engine.panel, engine.predict, engine._store
        engine._consumed_keys.add(7)
        with mock.patch("linuxboard.ibus_engine.GLib.source_remove") as remove_source:
            LinuxBoardEngine._close_runtime_resources(engine)
            LinuxBoardEngine._close_runtime_resources(engine)
        self.assertEqual(remove_source.call_args_list, [mock.call(101), mock.call(102)])
        resources[0].cancel.assert_called_once_with()
        resources[1].signal_unsubscribe.assert_called_once_with(44)
        for resource in resources[2:]:
            resource.close.assert_called_once_with()
        self.assertIsNone(engine.session)
        self.assertEqual(engine._consumed_keys, set())


class DebugPrivacyTests(unittest.TestCase):
    def test_debug_text_is_redacted_without_explicit_permission_or_learning(self):
        engine = FakeEngine()
        engine._debug_text_allowed = lambda: LinuxBoardEngine._debug_text_allowed(engine)
        engine.session.learning_allowed = True
        with mock.patch.dict(os.environ, {"LINUXBOARD_DEBUG_TEXT": ""}):
            self.assertNotIn("sensitive", LinuxBoardEngine._debug_text(engine, "sensitive"))
        with mock.patch.dict(os.environ, {"LINUXBOARD_DEBUG_TEXT": "1"}):
            self.assertEqual(LinuxBoardEngine._debug_text(engine, "sample"), repr("sample"))
            engine.session.learning_allowed = False
            self.assertNotIn("sensitive", LinuxBoardEngine._debug_text(engine, "sensitive"))


class KeyReleaseTrackingTests(unittest.TestCase):
    def test_release_of_unconsumed_key_passes_through_even_with_panel_visible(self):
        eng = FakeEngine()
        # F5 was never consumed by the engine; its release belongs to the app.
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFC2, 71, 0))

    def test_consumed_printable_key_swallows_only_its_own_release(self):
        eng = FakeEngine()
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("a"), 38, 0))
        self.assertEqual(eng.session.char_calls, 1)
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("a"), 38, REL))
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, ord("a"), 38, REL))  # duplicate release
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, ord("b"), 56, REL))  # other key

    def test_keycode_tracks_release_when_shift_changes_keyval(self):
        eng = FakeEngine()
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("A"), 38, SHIFT))
        # Shift released first: keyval is now lowercase 'a' but keycode is stable.
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("a"), 38, REL))

    def test_modifier_keys_always_pass_through(self):
        eng = FakeEngine()
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFE1, 50, 0))   # Shift_L press
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFE1, 50, REL))  # Shift_L release

    def test_shortcut_press_and_matching_release_are_consumed(self):
        eng = FakeEngine(shortcut=True)
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("g"), 42, CTRL | ALT))
        self.assertTrue(LinuxBoardEngine.do_process_key_event(eng, ord("g"), 42, REL | CTRL | ALT))
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, ord("g"), 42, REL))

    def test_non_printable_key_with_panel_visible_returns_native(self):
        eng = FakeEngine()
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFC2, 71, 0))  # F5
        self.assertEqual(eng.session.other_calls, 1)
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))
        eng.buffer = "dev"
        self.assertFalse(LinuxBoardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))


class ResetHandlingTests(unittest.TestCase):
    def test_post_key_reset_is_ignored_without_rerender(self):
        eng = FakeEngine()
        eng._last_key_result_time = time.monotonic()
        LinuxBoardEngine.do_reset(eng)
        self.assertEqual(eng.renders, 0)
        self.assertEqual(eng.session.reset_calls, 0)

    def test_genuine_reset_commits_and_renders(self):
        eng = FakeEngine()
        eng._last_key_result_time = time.monotonic() - 1.0
        LinuxBoardEngine.do_reset(eng)
        self.assertEqual(eng.session.reset_calls, 1)
        self.assertEqual(eng.renders, 1)


class FakePanel:
    def __init__(self):
        self.closed = 0
        self.updates = 0

    def close(self):
        self.closed += 1

    def update(self, ui, settings, cursor_rect, force_hide=False):
        self.updates += 1


class PanelSelectionTests(unittest.TestCase):
    def _engine(self, mode="auto", panel=None):
        eng = FakeEngine()
        eng._settings = {"panel": {"mode": mode}}
        eng.panel = panel
        eng._on_panel_click = lambda i: None
        return eng

    def test_wayland_selects_native_lookup_table(self):
        old_w, old_d = os.environ.get("WAYLAND_DISPLAY"), os.environ.get("DISPLAY")
        try:
            os.environ["WAYLAND_DISPLAY"] = "wayland-test"
            os.environ["DISPLAY"] = ":99"
            p = FakePanel()
            eng = self._engine("auto", p)
            LinuxBoardEngine._init_panel(eng)
            self.assertIsNone(eng.panel)
            self.assertEqual(p.closed, 1)  # previous custom overlay released
        finally:
            if old_w is None: os.environ.pop("WAYLAND_DISPLAY", None)
            else: os.environ["WAYLAND_DISPLAY"] = old_w
            if old_d is None: os.environ.pop("DISPLAY", None)
            else: os.environ["DISPLAY"] = old_d

    def test_native_mode_or_missing_display_disables_outer_panel(self):
        old_w, old_d = os.environ.get("WAYLAND_DISPLAY"), os.environ.get("DISPLAY")
        try:
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ["DISPLAY"] = ":99"
            p = FakePanel(); eng = self._engine("native", p)
            LinuxBoardEngine._init_panel(eng)
            self.assertIsNone(eng.panel)
            os.environ.pop("DISPLAY", None)
            p2 = FakePanel(); eng2 = self._engine("custom", p2)
            LinuxBoardEngine._init_panel(eng2)
            self.assertIsNone(eng2.panel)
        finally:
            if old_w is None: os.environ.pop("WAYLAND_DISPLAY", None)
            else: os.environ["WAYLAND_DISPLAY"] = old_w
            if old_d is None: os.environ.pop("DISPLAY", None)
            else: os.environ["DISPLAY"] = old_d


class FakeRenderEngine:
    def __init__(self):
        self._settings = {"panel": {"suffix_style": "underline", "suffix_color": "#7a7a7a"}}
        self.panel = None
        self._lookup_native_visible = False
        self._cursor_rect = (10, 20, 1, 18)
        self.preedit = []
        self.lookups = []
        self.hidden = 0

    def update_preedit_text(self, text, pos, visible):
        self.preedit.append((text.get_text(), pos, visible))

    def update_lookup_table(self, table, visible):
        cands = [table.get_candidate(i).get_text() for i in range(table.get_number_of_candidates())]
        self.lookups.append((visible, cands, table.get_cursor_pos(), table.get_page_size()))

    def hide_lookup_table(self):
        self.hidden += 1

    _log = staticmethod(lambda msg: None)


class NativeRenderTests(unittest.TestCase):
    def test_render_pushes_native_lookup_with_candidates_and_cursor(self):
        eng = FakeRenderEngine()
        ui = {"preedit": "dev", "preedit_visible": True, "suffix_len": 4,
              "candidates": [{"text": "development"}, {"text": "devil"}],
              "lookup_visible": True, "selection": True, "selected": 1}
        LinuxBoardEngine._render(eng, ui)
        self.assertEqual(eng.preedit[-1], ("dev", 3, True))
        self.assertEqual(len(eng.lookups), 1)
        visible, cands, cursor, page = eng.lookups[0]
        self.assertTrue(visible)
        self.assertEqual(cands, ["development", "devil"])
        self.assertEqual(cursor, 1)
        self.assertEqual(page, 2)

    def test_render_hides_lookup_when_no_candidates(self):
        eng = FakeRenderEngine()
        ui = {"preedit": "", "preedit_visible": False, "suffix_len": 0,
              "candidates": [], "lookup_visible": False, "selection": False, "selected": -1}
        LinuxBoardEngine._render(eng, ui)
        self.assertEqual(eng.hidden, 1)
        self.assertEqual(eng.preedit[-1], ("", 0, False))
        self.assertEqual(eng.lookups, [])

    def test_render_uses_custom_panel_and_hides_native_lookup(self):
        eng = FakeRenderEngine()
        eng.panel = FakePanel()
        eng._lookup_native_visible = True
        ui = {"preedit": "dev", "preedit_visible": True, "suffix_len": 4,
              "candidates": [{"text": "development"}], "lookup_visible": True,
              "selection": False, "selected": -1}
        LinuxBoardEngine._render(eng, ui)
        self.assertEqual(eng.panel.updates, 1)
        self.assertEqual(eng.hidden, 1)
        self.assertFalse(eng._lookup_native_visible)
        self.assertFalse(eng.lookups)


class ApplyWithReplacementTests(unittest.TestCase):
    class Sess:
        def __init__(self):
            self.notes = []

        def note_commit(self, text, delete_before=0):
            self.notes.append((text, delete_before))

    class Eng:
        def __init__(self):
            self.calls = []
            self.session = ApplyWithReplacementTests.Sess()
            self._last_key_result_time = 0.0

        def delete_surrounding_text(self, offset, n):
            self.calls.append(("delete", offset, n))

        def _commit(self, text):
            self.calls.append(("commit", text))

        def _render(self, ui):
            self.calls.append(("render", ui.get("editing_word", "")))

        def _log(self, msg):
            pass

    def test_apply_deletes_before_commit_and_notifies_session(self):
        eng = self.Eng()
        r = {"consume": True, "commit": "maman ", "delete_before": 3,
             "ui": {"preedit": "", "editing_word": ""}}
        self.assertTrue(LinuxBoardEngine._apply(eng, r))
        self.assertEqual(eng.calls[:2], [("delete", -3, 3), ("commit", "maman ")])

    def test_apply_without_delete_skips_delete_surrounding(self):
        eng = self.Eng()
        r = {"consume": True, "commit": "hello ", "ui": {"preedit": "", "editing_word": ""}}
        self.assertTrue(LinuxBoardEngine._apply(eng, r))
        self.assertEqual(eng.calls[0], ("commit", "hello "))


if __name__ == "__main__":
    unittest.main()
