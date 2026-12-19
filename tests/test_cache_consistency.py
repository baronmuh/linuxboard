import tempfile
import unittest
from pathlib import Path

from linuxboard import config
from linuxboard.prediction import PredictionEngine
from linuxboard.store import PersonalStore


class ModelCacheConsistencyTests(unittest.TestCase):
    def test_cached_totals_track_committed_events_external_changes_and_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "personal.db"
            store = PersonalStore(database_path)
            external_store = PersonalStore(database_path)
            try:
                store.record_event("en", "import", {"w": {"example": 12}}, ts=100)
                self.assertEqual(store.unigram_total("en"), (12, 0))
                store.record_event("en", "typing", {"w": {"example": 2}}, ts=200)
                self.assertEqual(store.unigram_total("en"), (12, 2))
                with self.assertRaises(RuntimeError):
                    with store.transaction():
                        store.record_event("en", "typing", {"w": {"example": 3}}, ts=300)
                        self.assertEqual(store.unigram_total("en"), (12, 5))
                        raise RuntimeError("rollback")
                self.assertEqual(store.unigram_total("en"), (12, 2))
                external_store.record_event("en", "typing", {"w": {"another": 5}}, ts=400)
                self.assertEqual(store.unigram_total("en"), (12, 7))
                store.forget_recent(since_ts=200, until_ts=200)
                self.assertEqual(store.unigram_total("en"), (12, 5))
            finally:
                external_store.close()
                store.close()

    def test_prediction_invalidates_cached_results_after_same_connection_learning(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "import", {"w": {"planet": 5}})
                self.assertEqual(prediction.completions("pla", ["en"], settings)[0]["word"], "planet")
                store.record_event("en", "typing", {"w": {"planning": 50}})
                self.assertEqual(prediction.completions("pla", ["en"], settings)[0]["word"], "planning")
                store.block_word("en", "planning")
                self.assertEqual(prediction.completions("pla", ["en"], settings)[0]["word"], "planet")
            finally:
                prediction.close()
                store.close()

    def test_correction_cache_preserves_the_typed_case(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "import", {"w": {"receive": 20}})
                lowercase = prediction.corrections("recieve", [], ["en"], settings)
                uppercase = prediction.corrections("RECIEVE", [], ["en"], settings)
                self.assertEqual(lowercase[0]["text"], "receive")
                self.assertEqual(uppercase[0]["text"], "RECEIVE")
            finally:
                prediction.close()
                store.close()

    def test_language_deletion_erases_deliberate_correction_rejections(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            try:
                for language in ("en", "fr"):
                    store.record_event(language, "typing", {"r": [["example", "exemple", 1]]})
                store.delete_language("en")
                self.assertFalse(store.deliberate_rejection_for_wrong(["en"], "example"))
                self.assertTrue(store.deliberate_rejection_for_wrong(["fr"], "example"))
            finally:
                store.close()


class CorrectionCandidateStatisticsTests(unittest.TestCase):
    def test_combined_lookup_matches_individual_queries_for_all_candidate_types(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            try:
                store.record_event("en", "typing", {"w": {"expected": 3},
                                                    "c": [["expeced", "expected", 2],
                                                          ["expeced", "exceeded", -1]],
                                                    "r": [["expeced", "exceeded", 1]]}, ts=100)
                candidates = ["expected", "exceeded", "unknown"]
                combined = store._correction_candidate_statistics("en", "expeced", candidates)
                counts = store.words_counts_batch("en", candidates)
                biases = store.correction_bias_batch("en", "expeced", candidates)
                deliberate = store.deliberate_correction_rejections_batch("en", "expeced", candidates)
                for candidate in candidates:
                    self.assertEqual(combined[candidate], (*counts.get(candidate, (0, 0, 0)),
                                                           *biases.get(candidate, (0, 0)),
                                                           deliberate.get(candidate, 0)))
            finally:
                store.close()
