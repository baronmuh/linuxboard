import itertools
import tempfile
import unittest
from pathlib import Path

from linuxboard import config
from linuxboard.prediction import PredictionEngine
from linuxboard.store import PersonalStore


class ContextualCompletionTests(unittest.TestCase):
    def test_prefix_candidates_include_frequent_words_beyond_alphabetical_cutoff(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=Path(directory))
            try:
                word_counts = {"pre" + "".join(suffix): 1
                               for suffix in itertools.product("abcdef", repeat=3)}
                word_counts["prevalent"] = 100
                store.record_event("en", "import", {"w": word_counts})
                settings = config.validate({"languages": ["en"], "advanced": {"max_candidates": 8}})
                self.assertEqual(prediction.completions("pre", ["en"], settings)[0]["word"], "prevalent")
            finally:
                prediction.close()
                store.close()

    def test_context_recovers_low_frequency_candidate_missing_from_prefix_pool(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=Path(directory))
            try:
                word_counts = {"pre" + "".join(suffix): 100
                               for suffix in itertools.product("abcdef", repeat=3)}
                word_counts["precipitation"] = 8
                store.record_event("en", "import", {"w": word_counts,
                                                    "n": [[2, "heavy", "precipitation", 8],
                                                          [3, "expect heavy", "precipitation", 8]]})
                settings = config.validate({"languages": ["en"], "advanced": {"max_candidates": 8}})
                self.assertNotIn("precipitation", [candidate["word"] for candidate in
                                                   prediction.completions("pre", ["en"], settings)])
                contextual_candidates = prediction.completions("pre", ["en"], settings,
                                                                context=["expect", "heavy"])
                self.assertEqual(contextual_candidates[0]["word"], "precipitation")
            finally:
                prediction.close()
                store.close()

    def test_supplementary_plane_characters_are_included_in_prefix_ranges(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=Path(directory))
            try:
                supplementary_word = "a\U00010428"
                store.record_event("en", "import", {"w": {supplementary_word: 5}})
                settings = config.validate({"languages": ["en"]})
                self.assertEqual(prediction.completions("a", ["en"], settings)[0]["word"], supplementary_word)
            finally:
                prediction.close()
                store.close()


class PersonalizedPriorTests(unittest.TestCase):
    def test_learning_adapts_rank_but_preserves_inline_completion_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            base_directory = Path(__file__).resolve().parents[1] / "linuxboard/data"
            prediction = PredictionEngine(store, base_dir=base_directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "typing", {"w": {"dev": 1, "development": 1}})
                suggestion = prediction.suggest("dev", ["abc"], False, settings)
                self.assertEqual(suggestion["active_completion"]["word"], "development")
                store.record_event("en", "import", {"w": {"devflux": 100}})
                candidates = prediction.completions("dev", ["en"], settings)
                self.assertEqual(candidates[0]["word"], "devflux")
            finally:
                prediction.close()
                store.close()

    def test_recency_extra_weight_halves_at_the_configured_half_life(self):
        settings = config.validate({"advanced": {"recency_half_life_days": 10}})
        newest_timestamp = 1000000
        current_time = newest_timestamp + 10 * 86400
        self.assertAlmostEqual(PredictionEngine._recency(newest_timestamp, settings, current_time), 1.25)
