import tempfile
import unittest
from pathlib import Path

from linuxboard import config
from linuxboard.prediction import PredictionEngine
from linuxboard.store import PersonalStore


class StatisticalNextPredictionTests(unittest.TestCase):
    def test_unigram_backoff_produces_predictions_after_sentence_ending_context(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "import", {"w": {"hello": 60, "goodbye": 3},
                                                    "n": [[2, "goodbye", "</s>", 3]]})
                candidates = prediction.next_words(["goodbye"], ["en"], settings, limit=5)
                self.assertEqual(candidates[0]["word"], "hello")
                self.assertNotIn("</s>", [candidate["word"] for candidate in candidates])
            finally:
                prediction.close()
                store.close()

    def test_strong_local_context_dominates_distant_associations(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "import", {"w": {"coffee": 60, "meeting": 1000},
                                                    "n": [[2, "drink", "coffee", 50],
                                                          [3, "we drink", "coffee", 50]],
                                                    "a": [["we", "meeting", 1000]]})
                candidates = prediction.next_words(["we", "drink"], ["en"], settings, limit=5)
                self.assertEqual(candidates[0]["word"], "coffee")
            finally:
                prediction.close()
                store.close()
