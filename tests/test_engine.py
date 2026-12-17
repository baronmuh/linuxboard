"""Unit and integration tests for the framework-independent typing engine."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Legacy French base dictionary is kept only as a test fixture (not installed
# by default).  New languages are exercised through imports in the tests.
os.environ.setdefault("GBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))

from gboard_linux import config  # noqa: E402
from gboard_linux.engine import TypingSession  # noqa: E402
from gboard_linux.importer import import_text_file  # noqa: E402
from gboard_linux.prediction import PredictionEngine  # noqa: E402
from gboard_linux.store import PersonalStore  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gbunit-")
        os.environ["GBOARD_HOME"] = self.tmp
        self.store = PersonalStore()
        self.settings = config.load_settings()
        self.store.reset_learning(keep_manual=False, keep_blocked=False)
        self.now = [time.time() - 3600]

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def session(self, settings=None, langs=None, now_fn=None):
        s = settings or self.settings
        if langs is not None:
            s = dict(s)
            s["languages"] = langs
            s["primary_language"] = langs[0]
            s = config.validate(s)
        return TypingSession(self.store, s, now_fn=now_fn or (lambda: self.now[0]))

    def type_word(self, ts, word, space=True):
        for ch in word:
            ts.handle_char(ch)
        return ts.handle_space() if space else None


class CompletionAndSpaceTests(Base):
    def test_inline_completion_and_space_acceptance(self):
        ts = self.session()
        for ch in "dev":
            ts.handle_char(ch)
        ui = ts.ui()
        self.assertEqual(ui["preedit"], "development")
        self.assertEqual(ui["suffix_len"], len("elopment"))
        self.assertTrue(ui["preedit_visible"])
        self.assertEqual(ts._suggestion["active_completion"]["suffix"], "elopment")
        self.assertEqual(ui["candidates"][0]["text"], "development")
        self.assertEqual(ui["candidates"][0]["kind"], "completion")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "development ")
        self.assertTrue(r["consume"])
        self.assertEqual(r["ui"]["preedit"], "")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 1))

    def test_continuing_to_type_dismisses_completion(self):
        ts = self.session()
        for ch in "dev":
            ts.handle_char(ch)
        ts.handle_char("i")
        self.assertEqual(ts.ui()["preedit"], "devil")
        self.assertTrue(ts.ui()["preedit"].startswith("devi"))
        self.assertNotEqual(ts.ui()["preedit"], "development")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "devil ")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 0))
        self.assertEqual(self.store.word_counts("en", "devil"), (0, 1))

    def test_completion_can_be_disabled(self):
        s = config.validate({**self.settings, "autocomplete": False})
        ts = self.session(s)
        for ch in "dev":
            ts.handle_char(ch)
        self.assertEqual(ts.ui()["preedit"], "dev")
        self.assertEqual(ts.ui()["suffix_len"], 0)
        r = ts.handle_space()
        self.assertEqual(r["commit"], "dev ")
        self.assertTrue(r["consume"])

    def test_sentence_start_ignores_opening_quotes_and_brackets(self):
        s = config.validate({**self.settings, "auto_capitalize": True})
        for prefix in ('"', 'Hello. "', "(", "Hello. (", "(Hello.) ", '"Hello." '):
            ts = self.session(s)
            ts.sync_surrounding(prefix, len(prefix), len(prefix))
            for ch in "dev":
                ts.handle_char(ch)
            self.assertEqual(ts.ui()["preedit"], "Development", repr(prefix))
            self.assertEqual(ts.handle_space()["commit"], "Development ", repr(prefix))
        ts = self.session(s)
        ts.sync_surrounding("Hello ", 6, 6)
        for ch in "dev":
            ts.handle_char(ch)
        self.assertEqual(ts.ui()["preedit"], "development")
        self.assertEqual(ts.handle_space()["commit"], "development ")

    def test_english_pronoun_i_is_capitalized(self):
        ts = self.session()
        ts.handle_char("i")
        self.assertEqual(ts.ui()["preedit"], "i")  # no inline replacement shown
        self.assertEqual(ts.ui()["candidates"][0]["text"], "I")
        self.assertEqual(ts.ui()["candidates"][0]["kind"], "correction")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "I ")
        self.assertEqual(self.store.word_counts("en", "i"), (0, 1))
        s_off = config.validate({**self.settings, "autocorrect": False})
        ts2 = self.session(s_off)
        ts2.handle_char("i")
        self.assertEqual(ts2.handle_space()["commit"], "i ")

    def test_inline_completion_off_requires_explicit_selection(self):
        s = config.validate({**self.settings, "inline_completion": False})
        ts = self.session(s)
        for ch in "dev":
            ts.handle_char(ch)
        ui = ts.ui()
        self.assertEqual(ui["preedit"], "dev")
        self.assertEqual(ui["suffix_len"], 0)
        self.assertIn("development", [c["text"] for c in ui["candidates"]])
        r = ts.handle_space()
        self.assertEqual(r["commit"], "dev ")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 0))
        self.assertEqual(self.store.word_counts("en", "dev"), (0, 1))
        # Explicit selection still accepts the completion from the panel.
        ts2 = self.session(s)
        for ch in "dev":
            ts2.handle_char(ch)
        ts2.handle_tab()
        self.assertEqual(ts2.ui()["preedit"], "development")
        r = ts2.handle_space()
        self.assertEqual(r["commit"], "development ")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 1))

    def test_inline_completion_toggle_invalidates_prediction_cache(self):
        s_off = config.validate({**self.settings, "inline_completion": False})
        s_on = config.validate({**self.settings, "inline_completion": True})
        predict = PredictionEngine(self.store)
        self.assertIsNone(predict.suggest("dev", [], True, s_off)["active_completion"])
        self.assertIsNotNone(predict.suggest("dev", [], True, s_on)["active_completion"])
        self.assertIsNone(predict.suggest("dev", [], True, s_off)["active_completion"])

    def test_accept_completion_on_space_can_be_disabled(self):
        s = config.validate({**self.settings, "accept_completion_on_space": False})
        ts = self.session(s)
        for ch in "dev":
            ts.handle_char(ch)
        # the completion may still be shown as a suggestion, but Space must not take it
        r = ts.handle_space()
        self.assertEqual(r["commit"], "dev ")
        self.assertEqual(self.store.word_counts("en", "dev"), (0, 1))

    def test_plain_word_commit_includes_space(self):
        ts = self.session()
        r = self.type_word(ts, "hello")
        self.assertEqual(r["commit"], "hello ")
        self.assertTrue(r["consume"])
        r2 = ts.handle_space()
        self.assertFalse(r2["consume"])
        self.assertIsNone(r2["commit"])
        self.assertEqual(ts.ui()["preedit"], "")

    def test_space_with_empty_buffer_returns_native_key(self):
        ts = self.session()
        r = ts.handle_space()
        self.assertFalse(r["consume"])
        self.assertIsNone(r["commit"])

    def test_next_word_prediction_requires_explicit_selection(self):
        ts = self.session()
        for word in ("I", "would", "like", "to"):
            self.type_word(ts, word)
        cands = [c["text"] for c in ts.ui()["candidates"]]
        self.assertIn("know", cands)
        self.assertIn("see", cands)
        self.assertIn("understand", cands)
        # Space with an empty buffer must never accept a prediction.
        r = ts.handle_space()
        self.assertFalse(r["consume"])
        self.assertIsNone(r["commit"])
        self.assertEqual([c["text"] for c in ts.ui()["candidates"]], cands)
        # Explicit selection: Tab, arrows, Enter.
        r = ts.handle_tab()
        self.assertTrue(r["consume"])
        self.assertTrue(r["ui"]["selection"])
        self.assertEqual(r["ui"]["selected"], 0)
        r = ts.handle_arrow("down")
        self.assertEqual(r["ui"]["selected"], 1)
        r = ts.handle_arrow("down")
        self.assertEqual(r["ui"]["selected"], 2)
        r = ts.handle_arrow("up")
        self.assertEqual(r["ui"]["selected"], 1)
        expected = ts.ui()["candidates"][1]["text"]
        r = ts.handle_enter()
        self.assertEqual(r["commit"], expected)
        self.assertTrue(r["consume"])
        self.assertFalse(r["ui"]["selection"])
        self.assertEqual(r["ui"]["preedit"], "")

    def test_selection_mode_escape_and_backspace(self):
        ts = self.session()
        for word in ("I", "would", "like", "to"):
            self.type_word(ts, word)
        ts.handle_tab()
        self.assertTrue(ts.selection_mode)
        r = ts.handle_backspace()
        self.assertTrue(r["consume"])
        self.assertFalse(ts.selection_mode)
        self.assertTrue(ts.buffer == "")
        ts.handle_tab()
        r = ts.handle_escape()
        self.assertTrue(r["consume"])
        self.assertFalse(ts.selection_mode)
        # Escape outside selection leaves text alone for the application.
        ts2 = self.session()
        for ch in "hello":
            ts2.handle_char(ch)
        r = ts2.handle_escape()
        self.assertEqual(r["commit"], "hello")
        self.assertFalse(r["consume"])

    def test_tab_and_arrows_normal_behavior_without_suggestions(self):
        ts = self.session()
        r = ts.handle_tab()
        self.assertFalse(r["consume"])
        self.assertFalse(ts.selection_mode)
        r = ts.handle_arrow("left")
        self.assertFalse(r["consume"])
        # With a typed buffer but no candidate chosen, Tab leaves composition.
        for ch in "hello":
            ts.handle_char(ch)
        r = ts.handle_tab()
        self.assertFalse(r["consume"])
        self.assertIn(r["commit"], ("hello", None))
        self.assertEqual(ts.buffer, "")

    def test_show_predictions_after_space_setting_is_honoured(self):
        s_true = config.validate({**self.settings,
                                  "panel": {**self.settings["panel"],
                                            "show_predictions_after_space": True}})
        ts = self.session(s_true)
        for ch in "I would like to ":
            if ch == " ":
                ts.handle_space()
            else:
                ts.handle_char(ch)
        cands_true = [c["text"] for c in ts.ui()["candidates"]]
        self.assertTrue(cands_true)
        s_false = config.validate({**self.settings,
                                   "panel": {**self.settings["panel"],
                                             "show_predictions_after_space": False}})
        ts2 = self.session(s_false)
        for ch in "I would like to ":
            if ch == " ":
                ts2.handle_space()
            else:
                ts2.handle_char(ch)
        self.assertEqual(ts2.ui()["candidates"], [])
        self.assertEqual(ts2.ui()["preedit"], "")
        # application-pushed surrounding text after a space must respect it too
        ts3 = self.session(s_false)
        ts3.sync_surrounding("I would like to ", 16, 16)
        self.assertEqual(ts3.ui()["candidates"], [])
        # explicitly selected next-word with Space still commits, then hides panel
        ts4 = self.session(s_true)
        for ch in "I would like to ":
            if ch == " ":
                ts4.handle_space()
            else:
                ts4.handle_char(ch)
        ts4.update_settings(s_false)
        ts4.handle_tab()
        r = ts4.handle_space()
        self.assertTrue(r["commit"].endswith(" "))
        self.assertEqual(r["ui"]["candidates"], [])
        self.assertEqual(r["ui"]["preedit"], "")

    def test_surrounding_context_updates_sentence_length(self):
        ts = self.session()
        ts.sync_surrounding("Hello brave new world ", 22, 22)
        self.assertEqual(ts.context_words, ["hello", "brave", "new", "world"])
        self.assertFalse(ts.sentence_start)
        self.assertEqual(ts.sentence_len, 4)
        self.assertFalse(hasattr(ts, "_sentence_len"))

    def test_show_suggestions_off_hides_ui(self):
        s = config.validate({**self.settings, "show_suggestions": False})
        ts = self.session(s)
        for ch in "dev":
            ts.handle_char(ch)
        self.assertFalse(ts.ui()["lookup_visible"])
        self.assertEqual(ts.ui()["candidates"], [])
        # completion still works when suggestions are hidden
        r = ts.handle_space()
        self.assertEqual(r["commit"], "development ")


class AutocorrectTests(Base):
    def test_recieve_space_autocorrects(self):
        ts = self.session()
        for ch in "recieve":
            ts.handle_char(ch)
        corr = ts._suggestion.get("active_correction")
        self.assertIsNotNone(corr)
        self.assertEqual(corr["word"], "receive")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "receive ")
        self.assertTrue(r["consume"])
        self.assertEqual(self.store.word_counts("en", "receive"), (0, 1))
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (1, 0))

    def test_autocorrect_disabled(self):
        s = config.validate({**self.settings, "autocorrect": False})
        ts = self.session(s)
        for ch in "recieve":
            ts.handle_char(ch)
        self.assertIsNone(ts._suggestion.get("active_correction"))
        # correction candidates may still be offered for explicit selection
        self.assertIn("receive", [c["text"] for c in ts.ui()["candidates"]])
        r = ts.handle_space()
        self.assertEqual(r["commit"], "recieve ")

    def test_correction_kind_toggles_are_independent(self):
        # autocorrect off, accent correction on (French): accent candidate offered but never auto-applied
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr",
                             "autocorrect": False, "accent_correction": True, "typo_correction": True})
        ts = self.session(s)
        for ch in "etre":
            ts.handle_char(ch)
        self.assertIsNone(ts._suggestion.get("active_correction"))
        self.assertIn("être", [c["text"] for c in ts.ui()["candidates"]])
        self.assertEqual(ts.handle_space()["commit"], "etre ")
        # all three off => no correction candidates at all (and no completion)
        s2 = config.validate({**self.settings, "autocorrect": False, "accent_correction": False,
                              "typo_correction": False, "autocomplete": False})
        ts2 = self.session(s2)
        for ch in "recieve":
            ts2.handle_char(ch)
        self.assertEqual(ts2.ui()["candidates"], [])
        self.assertIsNone(ts2._suggestion.get("active_correction"))
        # accent off, typo on: French accented variant must not sneak in through typo edits
        s3 = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr",
                              "autocorrect": True, "accent_correction": False, "typo_correction": True})
        ts3 = self.session(s3)
        for ch in "etre":
            ts3.handle_char(ch)
        self.assertIsNone(ts3._suggestion.get("active_correction"))

    def test_max_candidates_setting_changes_search_depth(self):
        predict = PredictionEngine(self.store)
        s_small = config.validate({**self.settings, "advanced": {**self.settings["advanced"],
                                                                  "max_candidates": 12}})
        s_big = config.validate({**self.settings, "advanced": {**self.settings["advanced"],
                                                                "max_candidates": 200}})
        predict.invalidate()
        small = predict.completions("de", ["en"], s_small, limit=40)
        predict.invalidate()
        big = predict.completions("de", ["en"], s_big, limit=40)
        self.assertLessEqual(len(small), 12)
        self.assertGreater(len(big), len(small))
        # changing the setting must invalidate the cached completion list
        again = predict.completions("de", ["en"], s_small, limit=40)
        self.assertEqual([c["word"] for c in again], [c["word"] for c in small])

    def test_import_and_personal_weights_shift_smoothed_next_word_distribution(self):
        self.store.record_event("en", "import", {"n": [[2, "zzctxzz", "alpha", 9]]},
                                ts=int(time.time()) - 100)
        self.store.record_event("en", "typing", {"n": [[2, "zzctxzz", "beta", 1]]},
                                ts=int(time.time()) - 50)
        predict = PredictionEngine(self.store)

        def prob(w, iw):
            s = config.validate({**self.settings, "learning": {**self.settings["learning"],
                                                               "import_weight": iw},
                                 "advanced": {**self.settings["advanced"], "personal_boost": 2.0}})
            predict.invalidate()
            return predict._next_prob("en", w, ["zzctxzz"], s)

        high_import_a, high_import_b = prob("alpha", 1.0), prob("beta", 1.0)
        low_import_a, low_import_b = prob("alpha", 0.1), prob("beta", 0.1)
        self.assertGreater(high_import_a, high_import_b)
        self.assertGreater(low_import_b, low_import_a)
        # Smoothed model probabilities are proper: observed alternatives sum < 1
        # and the personal boost still strongly favours the typed word at low import weight.
        self.assertGreater(low_import_b, low_import_a * 2.0)

    def test_threshold_blocks_low_confidence_correction(self):
        s = config.validate({**self.settings, "autocorrect_threshold": 0.95})
        ts = self.session(s)
        for ch in "recieve":
            ts.handle_char(ch)
        r = ts.handle_space()
        self.assertEqual(r["commit"], "recieve ")

    def test_rejected_correction_teaches_and_stops(self):
        # Two explicit Escape rejections make the typed form a real word, so it
        # must no longer be replaced by autocorrection.
        for round_no in range(2):
            ts = self.session()
            for ch in "recieve":
                ts.handle_char(ch)
            self.assertIsNotNone(ts._suggestion.get("active_correction"), f"round {round_no}")
            r = ts.handle_escape()
            self.assertEqual(r["commit"], "recieve")
        bias = self.store.correction_bias("en", "recieve", "receive")
        self.assertEqual(bias[1], 2)
        self.assertEqual(bias[0], 0)
        ts = self.session()
        for ch in "recieve":
            ts.handle_char(ch)
        self.assertIsNone(ts._suggestion.get("active_correction"))
        r = ts.handle_space()
        self.assertEqual(r["commit"], "recieve ")

    def test_accepted_correction_bias_positive(self):
        ts = self.session()
        for ch in "adn":
            ts.handle_char(ch)
        corr = ts._suggestion.get("active_correction")
        self.assertEqual(corr["word"], "and")
        ts.handle_space()
        a, r = self.store.correction_bias("en", "adn", "and")
        self.assertGreaterEqual(a, 1)

    def test_punctuation_commits_correction_plus_punct(self):
        ts = self.session()
        for ch in "recieve":
            ts.handle_char(ch)
        r = ts.handle_char(".")
        self.assertEqual(r["commit"], "receive.")
        self.assertTrue(r["consume"])

    def test_disabled_word_is_not_autocorrected_away(self):
        self.store.add_manual_word("en", "recieve")
        self.store.invalidate_caches()
        ts = self.session()
        for ch in "recieve":
            ts.handle_char(ch)
        self.assertIsNone(ts._suggestion.get("active_correction"))
        r = ts.handle_space()
        self.assertEqual(r["commit"], "recieve ")


class RejectedCorrectionTests(Base):
    def _auto_correct_then_retype(self, ts, wrong, right, prefix=""):
        ts.sync_surrounding(prefix, len(prefix), len(prefix))
        for ch in wrong:
            ts.handle_char(ch)
        ac = ts._suggestion.get("active_correction")
        self.assertIsNotNone(ac, f"no automatic correction for {wrong!r}")
        self.assertEqual(ac["word"], right)
        res = ts.handle_space()
        committed = res["commit"]
        self.assertEqual(committed, ac["text"] + " ")
        ts.note_commit(committed, 0)
        text = prefix + committed
        cursor = len(text)
        for _ in range(len(committed)):
            ts.handle_backspace()
            text = text[:cursor - 1]
            cursor -= 1
            ts.sync_surrounding(text, cursor, cursor)
        for ch in wrong:
            ts.handle_char(ch)
        res2 = ts.handle_space()
        self.assertEqual(res2["commit"], wrong + " ")
        return res, res2

    def test_retyping_original_after_autocorrect_is_learned_rejection(self):
        ts = self.session()
        self._auto_correct_then_retype(ts, "recieve", "receive", prefix="I really ")
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (1, 1))
        self.assertEqual(
            self.store.deliberate_correction_rejections_batch("en", "recieve", ["receive"]),
            {"receive": 1})
        self.assertGreater(self.store.word_counts("en", "recieve")[1], 0)
        assoc = [r["b"] for r in self.store.associations_after("en", "i")]
        self.assertIn("recieve", assoc)
        ts2 = self.session()
        for ch in "recieve":
            ts2.handle_char(ch)
        self.assertIsNone(ts2._suggestion.get("active_correction"))
        self.assertEqual(ts2.handle_space()["commit"], "recieve ")
        ts3 = self.session()
        for ch in "recieve":
            ts3.handle_char(ch)
        self.assertIsNone(ts3._suggestion.get("active_correction"))

    def test_deliberate_rejection_is_reversible_by_forget_and_word_delete(self):
        ts = self.session()
        self._auto_correct_then_retype(ts, "recieve", "receive")
        self.store.forget_recent(seconds=7200)
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (0, 0))
        self.assertEqual(
            self.store.deliberate_correction_rejections_batch("en", "recieve", ["receive"]), {})
        self.assertEqual(self.store.word_counts("en", "recieve"), (0, 0))
        ts = self.session()
        self._auto_correct_then_retype(ts, "recieve", "receive")
        self.store.delete_words("en", ["recieve"])
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (0, 0))
        self.assertFalse(self.store.deliberate_rejection_for_wrong(["en"], "recieve"))

    def test_private_mode_does_not_persist_rejection_feedback(self):
        private = config.validate({**self.settings, "private_mode": True})
        ts = self.session(private)
        self._auto_correct_then_retype(ts, "recieve", "receive")
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (0, 0))
        self.assertEqual(self.store.word_counts("en", "recieve"), (0, 0))
        self.assertFalse(self.store.deliberate_rejection_for_wrong(["en"], "recieve"))
        self.assertIn(("en", "recieve", "receive"), ts._session_rejected)

    def test_ordinary_editing_is_not_mistaken_for_rejection(self):
        ts = self.session()
        ts.sync_surrounding("", 0, 0)
        for ch in "recieve":
            ts.handle_char(ch)
        res = ts.handle_space()
        ts.note_commit(res["commit"], 0)
        text = res["commit"]
        for _ in range(len(res["commit"])):
            ts.handle_backspace()
            text = text[:-1]
            ts.sync_surrounding(text, len(text), len(text))
        for ch in "other":
            ts.handle_char(ch)
        self.assertEqual(ts.handle_space()["commit"], "other ")
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (1, 0))
        self.assertFalse(self.store.deliberate_rejection_for_wrong(["en"], "recieve"))

    def test_partial_retyping_does_not_feed_back_before_full_replacement(self):
        ts = self.session()
        ts.sync_surrounding("", 0, 0)
        for ch in "recieve":
            ts.handle_char(ch)
        res = ts.handle_space()
        ts.note_commit(res["commit"], 0)
        ts.handle_backspace()
        ts.handle_backspace()
        ts.sync_surrounding("recei", 5, 5)
        for ch in "ved":
            ts.handle_char(ch)
        ts.handle_space()
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (1, 0))
        self.assertFalse(self.store.deliberate_rejection_for_wrong(["en"], "recieve"))

    def test_rejection_works_in_french_fixture_and_import_only_spanish(self):
        fr = self.session(langs=["fr"])
        self._auto_correct_then_retype(fr, "etre", "être")
        self.assertEqual(self.store.correction_bias("fr", "etre", "être"), (1, 1))
        self.assertEqual(
            self.store.deliberate_correction_rejections_batch("fr", "etre", ["être"]),
            {"être": 1})
        corpus = Path(self.tmp) / "spanish.txt"
        corpus.write_text(("La canción suena bien en la radio. La canción es muy bonita. "
                           "Me gusta la canción cada mañana. ") * 30, encoding="utf-8")
        import_text_file(corpus, "es", store=self.store, dataset_name="spanish-corpus")
        es = self.session(langs=["es"])
        self._auto_correct_then_retype(es, "cancion", "canción", prefix="La ")
        self.assertEqual(self.store.correction_bias("es", "cancion", "canción"), (1, 1))
        self.assertEqual(
            self.store.deliberate_correction_rejections_batch("es", "cancion", ["canción"]),
            {"canción": 1})
        self.assertGreater(self.store.word_counts("es", "cancion")[1], 0)


class InPlaceEditingTests(Base):
    def _fr_session(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        return self.session(s)

    def test_backspace_from_committed_word_adapts_suggestions_and_space_replaces(self):
        ts = self._fr_session()
        ts.sync_surrounding("maman", 5, 5)
        # Resting at the end of an existing word must not show next-word noise.
        self.assertEqual(ts.ui()["candidates"], [])
        r = ts.handle_backspace()
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "mama")
        self.assertIn("maman", [c["text"] for c in ts.ui()["candidates"]])
        self.assertEqual(ts.ui()["preedit"], "")  # no duplicated preedit over committed text
        ts.sync_surrounding("mama", 4, 4)
        r = ts.handle_backspace()
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "mam")
        self.assertIn("maman", [c["text"] for c in ts.ui()["candidates"]])
        self.assertIn("mamie", [c["text"] for c in ts.ui()["candidates"]])
        self.assertEqual(ts._suggestion["active_completion"]["word"], "maman")
        r = ts.handle_space()
        self.assertTrue(r["consume"])
        self.assertEqual(r["commit"], "maman ")
        self.assertEqual(r.get("delete_before"), 3)
        self.assertEqual(ts.edit_word, "")
        self.assertEqual(self.store.word_counts("fr", "maman"), (0, 1))

    def test_inplace_selection_enter_replaces_without_space(self):
        ts = self._fr_session()
        ts.sync_surrounding("mam", 3, 3)
        ts.handle_backspace()  # now editing "ma" in place, suggestions available
        ts.sync_surrounding("ma", 2, 2)
        ts.handle_char("m")  # edit "mam" in place, passes through
        self.assertEqual(ts.edit_word, "mam")
        r = ts.handle_tab()
        self.assertTrue(r["consume"])
        self.assertTrue(ts.selection_mode)
        self.assertEqual(ts.ui()["preedit"], "")  # selection highlight only, no duplicate text
        first = ts.candidates[0]["word"]
        ts.handle_arrow("down")
        second = ts.candidates[1]["word"]
        r = ts.handle_enter()
        self.assertTrue(r["consume"])
        self.assertEqual(r["commit"], second)
        self.assertEqual(r.get("delete_before"), 3)
        self.assertNotEqual(first, second)
        self.assertEqual(ts.edit_word, "")

    def test_typing_at_end_of_existing_word_extends_in_place(self):
        ts = self._fr_session()
        ts.sync_surrounding("mam", 3, 3)
        r = ts.handle_char("a")
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "mama")
        self.assertEqual(ts.ui()["preedit"], "")
        self.assertEqual(ts.ui()["editing_word"], "mama")
        self.assertIn("maman", [c["text"] for c in ts.ui()["candidates"]])
        r = ts.handle_char("n")
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "maman")
        # "maman" is a complete word: Space is left native and learns it once.
        r = ts.handle_space()
        self.assertFalse(r["consume"])
        self.assertIsNone(r["commit"])
        self.assertEqual(ts.edit_word, "")
        self.assertEqual(self.store.word_counts("fr", "maman"), (0, 1))

    def test_mid_word_typing_is_literal_without_suggestions(self):
        ts = self.session()
        ts.sync_surrounding("hello", 2, 2)  # he|llo
        self.assertEqual(ts.ui()["candidates"], [])
        self.assertEqual(ts.ui()["preedit"], "")
        r = ts.handle_char("x")
        self.assertFalse(r["consume"])
        self.assertIsNone(r["commit"])
        self.assertEqual(ts.buffer, "")
        self.assertEqual(ts.ui()["preedit"], "")
        self.assertEqual(ts.ui()["candidates"], [])

    def test_cursor_inside_existing_word_does_not_offer_insertable_predictions(self):
        ts = self.session()
        ts.sync_surrounding("hello world", 8, 8)  # wo|rld
        self.assertEqual(ts.ui()["candidates"], [])
        self.assertEqual(ts.ui()["lookup_visible"], False)
        ts.sync_surrounding("I would like to know", 19, 19)
        self.assertEqual(ts.ui()["candidates"], [])

    def test_context_resets_at_sentence_boundary_and_quiet_start(self):
        ts = self.session()
        ts.sync_surrounding("I would like to understand. ", 27, 27)
        self.assertEqual(ts.context_words, [])
        self.assertTrue(ts.sentence_start)
        self.assertEqual(ts.ui()["candidates"], [])
        # After a completed new sentence word, only that sentence is context.
        ts.sync_surrounding("I would like to understand. We should ", 38, 38)
        self.assertEqual(ts.context_words, ["we", "should"])
        self.assertFalse(ts.sentence_start)
        # Typing a word then '.' leaves the new sentence quiet, not seeded from
        # the previous sentence.
        ts2 = self.session()
        ts2.sync_surrounding("I would like to ", 16, 16)
        ts2.handle_char("a")  # buffer "a"
        ts2.handle_char(".")  # boundary -> sentence end
        self.assertTrue(ts2.sentence_start)
        self.assertEqual(ts2.context_words, [])
        self.assertEqual(ts2.ui()["candidates"], [])

    def test_clearing_field_hides_predictions(self):
        ts = self.session()
        ts.sync_surrounding("I would like to ", 16, 16)
        self.assertTrue(ts.ui()["candidates"])
        ts.sync_surrounding("", 0, 0)
        self.assertEqual(ts.ui()["candidates"], [])
        self.assertFalse(ts.ui()["lookup_visible"])

    def test_unhandled_key_exits_inplace_edit_cleanly(self):
        ts = self._fr_session()
        ts.sync_surrounding("mam", 3, 3)
        ts.handle_char("a")
        self.assertEqual(ts.edit_word, "mama")
        r = ts.handle_other()  # e.g. Home / F-key
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "")
        self.assertEqual(ts.ui()["preedit"], "")
        self.assertEqual(ts.ui()["editing_word"], "")

    def test_quoted_word_is_learned_without_surrounding_quotes(self):
        ts = self.session()
        for ch in "'hello'":
            ts.handle_char(ch)
        r = ts.handle_space()
        self.assertEqual(r["commit"], "'hello' ")
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 1))
        self.assertEqual(self.store.word_counts("en", "'hello'"), (0, 0))
        self.assertEqual(ts.context_words, ["hello"])

    def test_case_statistics_are_learned_and_rolled_back(self):
        ts = self.session(now_fn=lambda: self.now[0])
        self.type_word(ts, "Paris")
        self.assertEqual(self.store.word_case_stats("en", "paris"), (1, 1))
        # Learned casing (base corpus says Paris is capitalised) restores the
        # capital for lowercase typing; the observed committed form is counted.
        r = self.type_word(ts, "paris")
        self.assertEqual(r["commit"], "Paris ")
        self.assertEqual(self.store.word_case_stats("en", "paris"), (2, 2))
        self.store.forget_recent(seconds=24 * 3600)
        self.assertEqual(self.store.word_case_stats("en", "paris"), (0, 0))

    def test_import_learns_word_casing_statistics(self):
        p = Path(self.tmp) / "case.txt"
        p.write_text(("Paris is a city. Paris is beautiful. The city is Paris.\n" * 5), encoding="utf-8")
        res = import_text_file(p, "en", self.store, dataset_name="case")
        caps, corpus = self.store.word_case_stats("en", "paris")
        self.assertGreater(corpus, 0)
        self.assertEqual(caps, corpus)
        self.store.remove_dataset(res["dataset_id"])
        self.assertEqual(self.store.word_case_stats("en", "paris"), (0, 0))

    def test_restoring_trailing_space_in_place_does_not_relearn_word(self):
        ts = self.session()
        ts.sync_surrounding("hello ", 6, 6)
        r = ts.handle_backspace()  # deletes space -> edits "hello" unchanged
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "hello")
        self.assertFalse(ts._edit_dirty)
        r = ts.handle_space()
        self.assertFalse(r["consume"])
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))
        # Actually changing the word in place does record the new spelling once.
        ts2 = self._fr_session()
        ts2.sync_surrounding("mam", 3, 3)
        ts2.handle_char("a")
        ts2.handle_char("n")
        self.assertTrue(ts2._edit_dirty)
        ts2.handle_space()
        # "maman" is complete, so Space is native and records one observation.
        self.assertEqual(self.store.word_counts("fr", "maman"), (0, 1))

    def test_inplace_edit_without_visible_suggestions_never_changes_word(self):
        for overrides in ({"inline_completion": False}, {"show_suggestions": False}):
            s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr", **overrides})
            ts = self.session(s)
            ts.sync_surrounding("mam", 3, 3)
            ts.handle_backspace()  # edit "ma"
            ts.sync_surrounding("ma", 2, 2)
            ts.handle_char("m")   # edit "mam"
            self.assertEqual(ts.edit_word, "mam")
            r = ts.handle_space()
            self.assertFalse(r["consume"], overrides)
            self.assertIsNone(r["commit"], overrides)
            self.assertEqual(ts.edit_word, "")

    def test_punctuation_after_inplace_edit_passes_through(self):
        ts = self.session()
        ts.sync_surrounding("hello", 5, 5)
        r = ts.handle_char(".")  # starts in-place edit "hello."? Actually word "hello" + "."
        self.assertFalse(r["consume"])
        self.assertEqual(ts.edit_word, "")
        self.assertEqual(ts.buffer, "")
        self.assertEqual(ts.ui()["preedit"], "")


class LanguageTests(Base):
    def test_french_accent_autocorrection(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        ts = self.session(s)
        for ch in "etre":
            ts.handle_char(ch)
        corr = ts._suggestion.get("active_correction")
        self.assertIsNotNone(corr)
        self.assertEqual(corr["word"], "être")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "être ")
        ts2 = self.session(s)
        for ch in "recu":
            ts2.handle_char(ch)
        self.assertEqual(ts2._suggestion["active_correction"]["word"], "reçu")

    def test_valid_french_words_are_not_silently_accented(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        predict = PredictionEngine(self.store)
        for context, typed in ((["je"], "mange"), (["je"], "regarde"), (["je"], "sais"),
                               (["il"], "la"), (["il"], "ou"), (["il"], "a")):
            r = predict.suggest(typed, context, False, s)
            ac = r["active_correction"]
            # The valid word is a competing hypothesis in the noisy-channel
            # posterior; even when an accented homograph is suggested, it stays
            # below the automatic acceptance threshold.
            th = float(s["autocorrect_threshold"])
            self.assertTrue(ac is None or ac["confidence"] < th, f"{context} {typed}: {ac}")
            self.assertIsNone(predict.accept_autocorrect(ac, s), f"{context} {typed}")
            ts = self.session(s)
            for ch in typed:
                ts.handle_char(ch)
            r = ts.handle_space()
            self.assertEqual(r["commit"], typed + " ", f"{context} {typed}")
        # Still offered as an explicit panel choice for a homograph.
        rows = predict.corrections("mange", ["je"], ["fr"], s)
        self.assertIn("mangé", [c["word"] for c in rows])
        self.assertTrue(all(c["confidence"] < float(s["autocorrect_threshold"])
                            for c in rows if c["word"] == "mangé"))
        # Clearly misspelled unaccented forms remain confident corrections.
        for typed, expected in (("ca", "ça"), ("tres", "très"), ("deja", "déjà"),
                                ("recu", "reçu"), ("etre", "être"), ("voila", "voilà")):
            r = predict.suggest(typed, [], False, s)
            self.assertEqual(r["active_correction"]["word"], expected, typed)
            self.assertGreaterEqual(r["active_correction"]["confidence"], 0.72, typed)

    def test_french_elision_accent_autocorrection(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        predict = PredictionEngine(self.store)
        for typed, expected in (("l'ecole", "l'école"), ("j'espere", "j'espère"),
                                ("l'hopital", "l'hôpital"), ("jusqu'a", "jusqu'à")):
            r = predict.suggest(typed, [], False, s)
            self.assertIsNotNone(r["active_correction"], typed)
            self.assertEqual(r["active_correction"]["word"], expected, typed)
            self.assertEqual(r["active_correction"]["why"], "accent")
            ts = self.session(s)
            for ch in typed:
                ts.handle_char(ch)
            r = ts.handle_space()
            self.assertEqual(r["commit"], expected + " ", typed)
        # Elision words are not proposed in English context.
        se = config.validate({**self.settings, "languages": ["en"], "primary_language": "en"})
        self.assertEqual(predict.corrections("don't", ["we"], ["en"], se), [])

    def test_french_context_distinguishes_resume(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        predict = PredictionEngine(self.store)
        r1 = predict.suggest("resume", ["je"], False, s)
        self.assertEqual(r1["active_correction"]["word"], "résume")
        r2 = predict.suggest("resume", ["un"], False, s)
        self.assertEqual(r2["active_correction"]["word"], "résumé")

    def test_bilingual_english_and_french(self):
        s = config.validate({**self.settings, "languages": ["en", "fr"], "primary_language": "en"})
        predict = PredictionEngine(self.store)
        r = predict.suggest("recieve", [], False, s)
        self.assertEqual(r["active_correction"]["word"], "receive")
        r = predict.suggest("etre", [], False, s)
        self.assertEqual(r["active_correction"]["word"], "être")

    def test_french_apostrophe_completion(self):
        s = config.validate({**self.settings, "languages": ["fr"], "primary_language": "fr"})
        ts = self.session(s)
        for ch in "l'":
            ts.handle_char(ch)
        # Elision prefix may complete (l'on, l'école…); it must keep the apostrophe.
        self.assertTrue(ts.ui()["preedit"].startswith("l'"))
        for ch in "école":
            ts.handle_char(ch)
        self.assertTrue(ts.buffer.startswith("l'"))
        self.assertIn(ts.buffer, ("l'école", "l'école"))

    def test_dead_key_acute_composes_e(self):
        ts = self.session()
        r = ts.handle_dead("\u0301", "´", "´")
        self.assertTrue(r["consume"])
        self.assertIn("´", r["ui"]["preedit"])
        r = ts.handle_char("e")
        self.assertEqual(ts.buffer, "é")
        self.assertEqual(r["ui"]["preedit"], "é")

    def test_dead_key_without_composable_letter_flushes_spacing(self):
        ts = self.session()
        ts.handle_dead("\u0301", "´", "´")
        ts.handle_char("x")
        self.assertEqual(ts.buffer, "´x")

    def test_double_dead_key_flushes_first_as_spacing(self):
        ts = self.session()
        ts.handle_dead("\u0301", "´", "´")
        ts.handle_dead("\u0302", "^", "^")
        self.assertEqual(ts.buffer, "´")
        ts.handle_char("e")
        self.assertEqual(ts.buffer, "´ê")


class LearningPrivacyTests(Base):
    def test_learning_counts_and_context(self):
        ts = self.session()
        self.type_word(ts, "hello")
        self.type_word(ts, "world")
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 1))
        self.assertEqual(self.store.word_counts("en", "world"), (0, 1))
        self.assertEqual(ts.context_words, ["hello", "world"])
        self.assertTrue(ts.candidates)
        # Next-word context is stored: "hello" -> "world"
        self.assertIn("world", [r[0] for r in self.store.next_word_counts("en", 2, "hello")])

    def test_private_mode_keeps_predicting_but_learns_nothing(self):
        ts = self.session()
        self.type_word(ts, "hello")
        before = self.store.word_counts("en", "zebra")
        ts.settings["private_mode"] = True
        ts._update_gate()
        self.assertTrue(ts.active)
        self.assertFalse(ts.learning_allowed)
        self.type_word(ts, "zebra")
        self.assertEqual(self.store.word_counts("en", "zebra"), before)
        ts.settings["private_mode"] = False
        ts._update_gate()
        self.type_word(ts, "zebra")
        self.assertEqual(self.store.word_counts("en", "zebra"), (0, 1))

    def test_assistant_disabled_passes_everything_through(self):
        s = config.validate({**self.settings, "enabled": False})
        ts = self.session(s)
        self.assertFalse(ts.active)
        for ch in "hello":
            r = ts.handle_char(ch)
            self.assertFalse(r["consume"])
            self.assertIsNone(r["commit"])
        r = ts.handle_space()
        self.assertFalse(r["consume"])
        self.assertEqual(ts.buffer, "")
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))

    def test_password_and_pin_disable_everything(self):
        ts = self.session()
        # build a genuine next-word prediction first, so we can check it is
        # dropped the moment a sensitive field gets focus
        for word in ("I", "would", "like", "to"):
            self.type_word(ts, word)
        self.assertTrue(ts.candidates)
        for purpose in ("PASSWORD", "PIN"):
            ts.set_content_type(purpose)
            self.assertFalse(ts.active)
            self.assertEqual(ts.ui()["candidates"], [])
            self.assertEqual(ts.ui()["preedit"], "")
            for ch in "secret":
                r = ts.handle_char(ch)
                self.assertFalse(r["consume"])
            r = ts.handle_space()
            self.assertFalse(r["consume"])
            self.assertEqual(self.store.word_counts("en", "secret"), (0, 0))
            self.assertEqual(ts.buffer, "")

    def test_password_private_hint_disables_everything(self):
        ts = self.session()
        ts.set_content_type("FREE_FORM", hint=0, private_hint=True)
        self.assertFalse(ts.active)
        r = ts.handle_char("a")
        self.assertFalse(r["consume"])

    def test_entering_password_discards_in_progress_composition(self):
        ts = self.session()
        for ch in "lang":
            ts.handle_char(ch)
        self.assertTrue(ts.buffer)
        ts.set_content_type("PASSWORD")
        self.assertFalse(ts.active)
        self.assertIsNone(ts.take_abandon_commit())  # must never be committed into the password
        self.assertEqual(ts.buffer, "")
        self.assertEqual(self.store.word_counts("en", "lang"), (0, 0))
        # terminal exclusion behaves the same way
        ts2 = self.session()
        for ch in "lang":
            ts2.handle_char(ch)
        ts2.set_content_type("TERMINAL")
        self.assertIsNone(ts2.take_abandon_commit())
        self.assertEqual(ts2.buffer, "")
        self.assertEqual(self.store.word_counts("en", "lang"), (0, 0))

    def test_focus_out_discards_uncommitted_composition(self):
        ts = self.session()
        for ch in "lang":
            ts.handle_char(ch)
        self.assertIsNone(ts.focus_out())
        self.assertEqual(ts.buffer, "")
        self.assertEqual(ts.preedit, "")
        self.assertEqual(self.store.word_counts("en", "lang"), (0, 0))

    def test_disabling_mid_composition_preserves_raw_text(self):
        ts = self.session()
        for ch in "keyb":
            ts.handle_char(ch)
        ts.settings["enabled"] = False
        ts.deactivate()
        self.assertEqual(ts.take_abandon_commit(), "keyb")
        self.assertEqual(ts.buffer, "")
        self.assertEqual(self.store.word_counts("en", "keyb"), (0, 0))

    def test_non_prose_fields_pass_through_untouched(self):
        for purpose in ("NUMBER", "DIGITS", "PHONE", "URL", "EMAIL"):
            ts = self.session()
            ts.set_content_type(purpose)
            self.assertFalse(ts.active, purpose)
            for ch in "user42.name@example.com":
                r = ts.handle_char(ch)
                self.assertFalse(r["consume"], f"{purpose}:{ch}")
                self.assertIsNone(r["commit"])
                self.assertEqual(r["ui"]["preedit"], "")
            r = ts.handle_space()
            self.assertFalse(r["consume"])
            self.assertEqual(ts.buffer, "")
            # prose purposes remain assisted
            for prose in ("FREE_FORM", "ALPHA", "NAME"):
                ts2 = self.session()
                ts2.set_content_type(prose)
                self.assertTrue(ts2.active, prose)

    def test_terminal_purpose_and_exclude_toggle(self):
        ts = self.session()
        ts.set_content_type("TERMINAL")
        self.assertFalse(ts.active)
        self.assertFalse(ts.handle_char("a")["consume"])
        s = config.validate({**self.settings, "exclusions": {"exclude_terminals": False}})
        ts2 = self.session(s)
        ts2.set_content_type("TERMINAL")
        self.assertTrue(ts2.active)

    def test_app_exclusion_and_whitelist_are_enforced(self):
        ts = self.session()
        ts.set_app_excluded(True)
        self.assertFalse(ts.active)
        self.assertFalse(ts.handle_char("a")["consume"])
        ts.set_app_excluded(False)
        self.assertTrue(ts.active)

    def test_learning_master_switch(self):
        s = config.validate({**self.settings, "learning": {"enabled": False}})
        ts = self.session(s)
        self.assertTrue(ts.active)
        self.assertFalse(ts.learning_allowed)
        self.type_word(ts, "hello")
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))

    def test_auto_capitalize_only_at_sentence_start(self):
        s = config.validate({**self.settings, "auto_capitalize": True})
        ts = self.session(s)
        for ch in "dev":
            ts.handle_char(ch)
        self.assertEqual(ts.ui()["preedit"], "Development")
        r = ts.handle_space()
        self.assertEqual(r["commit"], "Development ")
        for ch in "hello":
            ts.handle_char(ch)
        self.assertEqual(ts.ui()["preedit"], "hello")
        # Declining/ignoring a suggestion keeps the user's typed lowercase text.
        ts2 = self.session(s)
        for ch in "hello":
            ts2.handle_char(ch)
        self.assertEqual(ts2.ui()["preedit"], "hello")
        r = ts2.handle_space()
        self.assertEqual(r["commit"], "hello ")
        # Same at the start of a new sentence: raw typed word is untouched.
        ts3 = self.session(s)
        ts3.sync_surrounding("First sentence. ", 16, 16)
        for ch in "world":
            ts3.handle_char(ch)
        self.assertEqual(ts3.ui()["preedit"], "world")
        r = ts3.handle_space()
        self.assertEqual(r["commit"], "world ")


class DictionaryBlockedTests(Base):
    def test_personal_dictionary_word_is_suggested(self):
        self.store.add_manual_word("en", "photobioreactor")
        self.store.invalidate_caches()
        predict = PredictionEngine(self.store)
        cands = predict.completions("photobio", ["en"], self.settings, limit=8)
        self.assertIn("photobioreactor", [c["text"] for c in cands])
        # manual word is always treated as a real word (never autocorrected)
        self.assertTrue(predict.typed_is_real_word("photobioreactor", ["en"]))

    def test_blocked_word_hidden_and_not_learned(self):
        self.store.block_word("en", "development")
        self.store.invalidate_caches()
        predict = PredictionEngine(self.store)
        cands = predict.completions("dev", ["en"], self.settings, limit=8)
        self.assertNotIn("development", [c["text"] for c in cands])
        ts = self.session()
        for ch in "devel":
            ts.handle_char(ch)
        self.assertNotIn("development", [c["text"] for c in ts.candidates])
        self.type_word(ts, "development")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 0))
        # the standard dictionary entry still exists independently of blocking
        self.assertTrue(predict.base("en").is_word("development"))

    def test_deleting_statistics_keeps_standard_dictionary_word(self):
        self.store.add_manual_word("en", "quantumly")
        ts = self.session()
        self.type_word(ts, "development")
        self.assertEqual(self.store.word_counts("en", "development"), (0, 1))
        self.store.delete_words("en", ["development"], block=False)
        self.assertEqual(self.store.word_counts("en", "development"), (0, 0))
        predict = PredictionEngine(self.store)
        self.assertTrue(predict.base("en").is_word("development"))
        # standard word still appears in completions (base dictionary preserved)
        self.assertIn("development", [c["text"] for c in predict.completions("dev", ["en"], self.settings, limit=8)])
        # manual entry remains after word statistics reset
        self.assertIn("quantumly", self.store.manual_words("en"))

    def test_dictionary_is_per_language(self):
        self.store.add_manual_word("en", "colour")
        self.store.add_manual_word("fr", "couleur")
        self.assertIn("colour", self.store.manual_words("en"))
        self.assertNotIn("colour", self.store.manual_words("fr"))
        self.assertIn("couleur", self.store.manual_words("fr"))
        self.store.remove_manual_word("fr", "couleur")
        self.assertNotIn("couleur", self.store.manual_words("fr"))
        self.assertIn("colour", self.store.manual_words("en"))

    def test_blocked_word_listed_by_search_and_count(self):
        self.store.block_word("en", "OnlyBlocked")
        rows = self.store.search_vocabulary("onlyblocked", lang="en")
        self.assertEqual([r["word"] for r in rows], ["onlyblocked"])
        self.assertTrue(rows[0]["blocked"])
        self.assertEqual(self.store.vocabulary_count("onlyblocked", "en"), 1)
        self.store.unblock_word("en", "onlyblocked")
        self.assertEqual(self.store.search_vocabulary("onlyblocked", lang="en"), [])

    def test_removing_word_removes_associated_counts(self):
        ts = self.session()
        self.type_word(ts, "hello")
        self.type_word(ts, "world")
        self.type_word(ts, "hello")
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 2))
        self.store.delete_words("en", ["hello"], block=False)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))


class ForgetAndImportTests(Base):
    def test_forget_recent_rolls_back_counts_exactly(self):
        ts = self.session(now_fn=lambda: self.now[0])
        for _ in range(5):
            self.type_word(ts, "walrus")
        self.assertEqual(self.store.word_counts("en", "walrus"), (0, 5))
        self.now[0] = time.time() - 50
        for _ in range(3):
            self.type_word(ts, "walrus")
        self.assertEqual(self.store.word_counts("en", "walrus"), (0, 8))
        res = self.store.forget_recent(seconds=300)
        self.assertEqual(res["events"], 3)
        self.assertEqual(self.store.word_counts("en", "walrus"), (0, 5))
        # old knowledge stays usable
        predict = PredictionEngine(self.store)
        self.assertTrue(predict.typed_is_real_word("walrus", ["en"]))
        # second forget removes the earlier five as well
        self.store.forget_recent(seconds=24 * 3600)
        self.assertEqual(self.store.word_counts("en", "walrus"), (0, 0))

    def test_forget_preserves_manual_dictionary_and_blocked(self):
        self.store.add_manual_word("en", "keepword")
        self.store.block_word("en", "badword")
        self.now[0] = time.time() - 30
        ts = self.session(now_fn=lambda: self.now[0])
        for _ in range(3):
            self.type_word(ts, "hello")
        self.store.forget_recent(seconds=300)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))
        self.assertIn("keepword", self.store.manual_words("en"))
        self.assertIn("badword", self.store.blocked_set("en"))

    def test_import_text_file_and_dataset_removal_rolls_back(self):
        p = Path(self.tmp) / "sample.txt"
        p.write_text(("The photobioreactor calibration adjusts the photobioreactor lighting. "
                      "Algal growth depends on photobioreactor calibration and careful mixing.\n") * 20,
                     encoding="utf-8")
        res = import_text_file(p, "en", self.store, dataset_name="sample")
        self.assertGreater(res["tokens"], 100)
        self.assertGreater(res["batches"], 0)
        self.assertEqual(len(self.store.list_datasets()), 1)
        self.assertGreater(self.store.word_counts("en", "photobioreactor")[0], 0)
        predict = PredictionEngine(self.store)
        self.assertIn("photobioreactor", [c["text"] for c in predict.completions("photobio", ["en"], self.settings, limit=8)])
        # dataset removal zeroes the imported statistics
        removed = self.store.remove_dataset(res["dataset_id"])
        self.assertEqual(removed["events"], res["batches"])
        self.assertEqual(self.store.word_counts("en", "photobioreactor"), (0, 0))
        self.assertEqual(self.store.list_datasets(), [])

    def test_forget_window_reverts_import_but_keeps_older_knowledge(self):
        p1 = Path(self.tmp) / "old.txt"
        p1.write_text("Quantum photonics calibration notes.\n" * 10, encoding="utf-8")
        old_ts = int(time.time()) - 7200
        import_text_file(p1, "en", self.store, dataset_name="old", timestamp=old_ts)
        # simulate old knowledge recorded at old timestamp by updating words last_used? counts exist
        old_count = self.store.word_counts("en", "qubits")[0]
        p2 = Path(self.tmp) / "new.txt"
        p2.write_text("Qubits qubits qubits new material.\n" * 10, encoding="utf-8")
        import_text_file(p2, "en", self.store, dataset_name="new", timestamp=int(time.time()) - 10)
        self.assertGreater(self.store.word_counts("en", "qubits")[0], 0)
        self.store.forget_recent(seconds=300)
        # recent import's contribution to 'qubits' gone; older import has no 'qubits' -> zero
        self.assertEqual(self.store.word_counts("en", "qubits")[0], 0)
        # old dataset still present, new dataset's events removed
        names = [d["name"] for d in self.store.list_datasets()]
        self.assertIn("old", names)
        self.assertNotIn("new", names)

    def test_forget_after_typing_reverts_corrections_but_keeps_old_ngrams(self):
        ts = self.session(now_fn=lambda: self.now[0])
        self.type_word(ts, "hello")
        self.type_word(ts, "world")
        # accept one autocorrection in the recent window
        self.now[0] = time.time() - 10
        for ch in "recieve":
            ts.handle_char(ch)
        ts.handle_space()
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (1, 0))
        before_next = self.store.next_word_counts_total("en", 2, "hello")
        self.assertGreater(before_next, 0)
        self.store.forget_recent(seconds=300)
        self.assertEqual(self.store.correction_bias("en", "recieve", "receive"), (0, 0))
        # older bigram knowledge is preserved
        self.assertEqual(self.store.next_word_counts_total("en", 2, "hello"), before_next)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 1))

    def test_forget_recent_reverts_recent_ngrams(self):
        self.now[0] = time.time() - 10
        ts = self.session(now_fn=lambda: self.now[0])
        self.type_word(ts, "hello")
        self.type_word(ts, "world")
        self.assertGreater(self.store.next_word_counts_total("en", 2, "hello"), 0)
        self.store.forget_recent(seconds=300)
        self.assertEqual(self.store.next_word_counts_total("en", 2, "hello"), 0.0)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))
        self.assertEqual(self.store.word_counts("en", "world"), (0, 0))

    def test_forget_recent_language_filter_applies_to_imports(self):
        now = int(time.time())
        self.store.record_event("en", "typing", {"w": {"englishrecent": 3}}, ts=now - 10)
        self.store.record_event("fr", "typing", {"w": {"motrecent": 3}}, ts=now - 10)
        self.store.record_event("en", "import", {"w": {"englishimport": 5}}, ts=now - 20)
        self.store.record_event("fr", "import", {"w": {"motimporte": 5}}, ts=now - 20)
        res = self.store.forget_recent(seconds=300, lang="en")
        self.assertEqual(res["events"], 2)
        self.assertEqual(self.store.word_counts("en", "englishrecent"), (0, 0))
        self.assertEqual(self.store.word_counts("en", "englishimport"), (0, 0))
        self.assertEqual(self.store.word_counts("fr", "motrecent"), (0, 3))
        self.assertEqual(self.store.word_counts("fr", "motimporte"), (5, 0))
        self.assertGreaterEqual(res["words"], 2)
        self.assertGreaterEqual(res["ngrams"], 0)

    def test_forget_recent_aggregates_mixed_import_and_typing_exactly(self):
        now = int(time.time())
        self.store.record_event("en", "typing", {"w": {"w": 2}}, ts=now - 3600)
        # recent window: an import adds 5, typing adds 3, a rejection and an accept
        self.store.record_event("en", "import", {"w": {"w": 5},
                                                 "n": [[2, "<s>", "w", 5]]}, ts=now - 20)
        self.store.record_event("en", "typing", {"w": {"w": 3},
                                                 "n": [[2, "<s>", "w", 3]],
                                                 "c": [["teh", "the", 1], ["adn", "and", -1]],
                                                 "s": {"words": 3}}, ts=now - 10)
        self.assertEqual(self.store.word_counts("en", "w"), (5, 5))
        res = self.store.forget_recent(seconds=300)
        self.assertEqual(res["events"], 2)
        self.assertEqual(self.store.word_counts("en", "w"), (0, 2))
        self.assertEqual(self.store.next_word_counts_total("en", 2, "<s>"), 0.0)
        self.assertEqual(self.store.correction_bias("en", "teh", "the"), (0, 0))
        self.assertEqual(self.store.correction_bias("en", "adn", "and"), (0, 0))
        self.assertEqual(self.store.style_counts("en").get("words", 0), 0)

    def test_forget_recent_missing_window_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.store.forget_recent()

    def test_word_management_api_is_case_insensitive(self):
        self.store.add_manual_word("en", "MixedWord")
        self.assertIn("mixedword", self.store.manual_words("en"))
        self.store.block_word("en", "BLOCKEDWORD")
        self.assertIn("blockedword", self.store.blocked_set("en"))
        self.store.unblock_word("en", "BlockedWord")
        self.assertNotIn("blockedword", self.store.blocked_set("en"))
        self.store.remove_manual_word("en", "MIXEDWORD")
        self.assertNotIn("mixedword", self.store.manual_words("en"))
        ts = self.session()
        self.type_word(ts, "resetme")
        self.assertTrue(self.store.reset_word_statistics("en", "RESETME"))
        self.assertEqual(self.store.word_counts("en", "resetme"), (0, 0))

    def test_import_model_into_itself_is_rejected_and_search_limits_clamped(self):
        with self.assertRaises(ValueError):
            self.store.import_from(self.store.path)
        for _ in range(5):
            self.store.add_manual_word("en", "word" + str(_))
        self.assertEqual(len(self.store.search_vocabulary("", limit=-3)), 1)
        self.assertEqual(len(self.store.search_vocabulary("", limit=999999)), 5)
        self.assertEqual(self.store.search_vocabulary("", offset=-10, limit=2)[0]["word"], "word0")

    def test_prune_history_keeps_counts_but_limits_rollback(self):
        old = int(time.time()) - 40 * 86400
        self.store.record_event("en", "typing", {"w": {"ancient": 2}}, ts=old)
        recent = int(time.time()) - 60
        self.store.record_event("en", "typing", {"w": {"recentword": 1}}, ts=recent)
        self.assertEqual(self.store.word_counts("en", "ancient"), (0, 2))
        removed = self.store.prune_history(30)
        self.assertGreaterEqual(removed, 1)
        # counts from the expired event are still materialised
        self.assertEqual(self.store.word_counts("en", "ancient"), (0, 2))
        self.assertEqual(self.store.word_counts("en", "recentword"), (0, 1))
        # recent window rollback still works
        self.store.forget_recent(seconds=300)
        self.assertEqual(self.store.word_counts("en", "recentword"), (0, 0))
        # the pruned older event can no longer be rolled back
        self.store.forget_recent(seconds=60 * 86400)
        self.assertEqual(self.store.word_counts("en", "ancient"), (0, 2))

    def test_export_import_model_round_trip(self):
        self.store.add_manual_word("en", "roundtripword")
        self.store.block_word("en", "blockedword")
        ts = self.session()
        self.type_word(ts, "hello")
        out = Path(self.tmp) / "model.gboard"
        self.store.export_to(out)
        self.assertTrue(out.exists())
        before_manual = self.store.manual_words("en")
        self.store.reset_learning(keep_manual=False, keep_blocked=False)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 0))
        res = self.store.import_from(out)
        self.assertTrue(res)
        self.assertEqual(self.store.word_counts("en", "hello"), (0, 1))
        self.assertIn("roundtripword", self.store.manual_words("en"))
        self.assertIn("blockedword", self.store.blocked_set("en"))


class ResumePerformanceTests(Base):
    def test_base_model_prepare_is_idempotent(self):
        from gboard_linux.base import BaseModel
        b = BaseModel("en")
        try:
            b.prepare()
            first = b.prefix("de", 10)
            b.prepare()
            self.assertEqual(b.prefix("de", 10), first)
            self.assertTrue(first)
        finally:
            b.close()

    def test_suggestions_are_fast(self):
        predict = PredictionEngine(self.store)
        # warm up
        predict.suggest("dev", [], False, self.settings)
        t0 = time.perf_counter()
        n = 20
        for _ in range(n):
            predict.suggest("recieve", ["i"], False, self.settings)
            predict.suggest("the", [], False, self.settings)
            predict.next_words(["i", "would", "like", "to"], ["en"], self.settings)
        elapsed = (time.perf_counter() - t0) / (n * 3) * 1000
        self.assertLess(elapsed, 25.0, f"average suggestion pipeline too slow: {elapsed:.2f} ms")

    def test_engine_ui_snapshot_is_cheap(self):
        ts = self.session()
        for ch in "development":
            ts.handle_char(ch)
        t0 = time.perf_counter()
        for _ in range(2000):
            ts.ui()
        elapsed = (time.perf_counter() - t0) * 1000
        self.assertLess(elapsed, 100.0, f"2000 UI snapshots took {elapsed:.1f} ms")


if __name__ == "__main__":
    unittest.main(verbosity=2)
