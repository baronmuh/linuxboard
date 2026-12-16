"""Adapter-level tests for the IBus engine without a running IBus daemon.

Calls the real ``GboardEngine.do_process_key_event`` / ``do_reset`` methods on a
lightweight fake engine object so key-release bookkeeping and reset handling are
tested deterministically.  Full integration is covered by tests/e2e/run_e2e.sh.
"""
from __future__ import annotations

import time
import unittest

import gi
gi.require_version("IBus", "1.0")
from gi.repository import IBus  # noqa: E402

from gboard_linux.ibus_engine import GboardEngine  # noqa: E402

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

    _key_token = staticmethod(GboardEngine._key_token)

    def _ask_surrounding(self):
        return False


class KeyReleaseTrackingTests(unittest.TestCase):
    def test_release_of_unconsumed_key_passes_through_even_with_panel_visible(self):
        eng = FakeEngine()
        # F5 was never consumed by the engine; its release belongs to the app.
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFC2, 71, 0))

    def test_consumed_printable_key_swallows_only_its_own_release(self):
        eng = FakeEngine()
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("a"), 38, 0))
        self.assertEqual(eng.session.char_calls, 1)
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("a"), 38, REL))
        self.assertFalse(GboardEngine.do_process_key_event(eng, ord("a"), 38, REL))  # duplicate release
        self.assertFalse(GboardEngine.do_process_key_event(eng, ord("b"), 56, REL))  # other key

    def test_keycode_tracks_release_when_shift_changes_keyval(self):
        eng = FakeEngine()
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("A"), 38, SHIFT))
        # Shift released first: keyval is now lowercase 'a' but keycode is stable.
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("a"), 38, REL))

    def test_modifier_keys_always_pass_through(self):
        eng = FakeEngine()
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFE1, 50, 0))   # Shift_L press
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFE1, 50, REL))  # Shift_L release

    def test_shortcut_press_and_matching_release_are_consumed(self):
        eng = FakeEngine(shortcut=True)
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("g"), 42, CTRL | ALT))
        self.assertTrue(GboardEngine.do_process_key_event(eng, ord("g"), 42, REL | CTRL | ALT))
        self.assertFalse(GboardEngine.do_process_key_event(eng, ord("g"), 42, REL))

    def test_non_printable_key_with_panel_visible_returns_native(self):
        eng = FakeEngine()
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFC2, 71, 0))  # F5
        self.assertEqual(eng.session.other_calls, 1)
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))
        eng.buffer = "dev"
        self.assertFalse(GboardEngine.do_process_key_event(eng, 0xFFC2, 71, REL))


class ResetHandlingTests(unittest.TestCase):
    def test_post_key_reset_is_ignored_without_rerender(self):
        eng = FakeEngine()
        eng._last_key_result_time = time.monotonic()
        GboardEngine.do_reset(eng)
        self.assertEqual(eng.renders, 0)
        self.assertEqual(eng.session.reset_calls, 0)

    def test_genuine_reset_commits_and_renders(self):
        eng = FakeEngine()
        eng._last_key_result_time = time.monotonic() - 1.0
        GboardEngine.do_reset(eng)
        self.assertEqual(eng.session.reset_calls, 1)
        self.assertEqual(eng.renders, 1)


if __name__ == "__main__":
    unittest.main()
