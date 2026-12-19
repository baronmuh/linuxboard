import itertools
import tempfile
import unittest
from pathlib import Path

from linuxboard import config
from linuxboard.model.edit_distance import _bounded_edit_distance
from linuxboard.prediction import PredictionEngine
from linuxboard.store import PersonalStore
from linuxboard.tokenizer import graphemes


def full_edit_distance(source, target):
    rows = [[0] * (len(target) + 1) for _ in range(len(source) + 1)]
    for source_position in range(len(source) + 1):
        rows[source_position][0] = source_position
    for target_position in range(len(target) + 1):
        rows[0][target_position] = target_position
    for source_position in range(1, len(source) + 1):
        for target_position in range(1, len(target) + 1):
            rows[source_position][target_position] = min(
                rows[source_position - 1][target_position] + 1,
                rows[source_position][target_position - 1] + 1,
                rows[source_position - 1][target_position - 1]
                + (source[source_position - 1] != target[target_position - 1]))
            if (source_position > 1 and target_position > 1
                    and source[source_position - 1] == target[target_position - 2]
                    and source[source_position - 2] == target[target_position - 1]):
                rows[source_position][target_position] = min(rows[source_position][target_position],
                                                             rows[source_position - 2][target_position - 2] + 1)
    return rows[-1][-1]


class ContextualEditDistanceTests(unittest.TestCase):
    def test_banded_distance_matches_full_distance_for_all_short_sequences(self):
        words = [list(word) for length in range(5) for word in itertools.product("abc", repeat=length)]
        for source in words:
            for target in words:
                expected = full_edit_distance(source, target)
                self.assertEqual(_bounded_edit_distance(source, target, 2), expected if expected <= 2 else None)

    def test_context_recovers_two_edit_errors_using_observed_vocabulary(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"]})
            try:
                store.record_event("en", "import", {"w": {"receive": 40, "report": 40},
                                                    "n": [[2, "please", "receive", 40]]})
                self.assertEqual(_bounded_edit_distance(graphemes("rexeve"), graphemes("receive"), 2), 2)
                self.assertEqual(prediction.corrections("rexeve", [], ["en"], settings), [])
                candidates = prediction.corrections("rexeve", ["please"], ["en"], settings)
                self.assertEqual(candidates[0]["word"], "receive")
                self.assertEqual(candidates[0]["cost"], 2.0)
                self.assertIsNone(prediction.accept_autocorrect(candidates[0], settings))
                store.record_event("en", "typing", {"c": [["rexeve", "receive", 1]]})
                learned_candidates = prediction.corrections("rexeve", ["please"], ["en"], settings)
                self.assertTrue(learned_candidates[0]["auto_ok"])
            finally:
                prediction.close()
                store.close()
