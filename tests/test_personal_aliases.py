import tempfile
import unittest
from pathlib import Path

from linuxboard import config
from linuxboard.prediction import PredictionEngine
from linuxboard.store import PersonalStore


class PersonalAliasTests(unittest.TestCase):
    def test_imported_words_restore_multiple_diacritics_without_base_model(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            try:
                store.record_event("fr", "import", {"w": {"élève": 100, "élevé": 1}})
                settings = config.validate({"languages": ["fr"], "typo_correction": False})
                candidates = prediction.corrections("eleve", [], ["fr"], settings)
                self.assertEqual(candidates[0]["word"], "élève")
                self.assertEqual(candidates[0]["why"], "accent")
                self.assertIsNotNone(prediction.accept_autocorrect(candidates[0], settings))
                settings["accent_correction"] = False
                self.assertFalse(prediction.corrections("eleve", [], ["fr"], settings))
            finally:
                prediction.close()
                store.close()

    def test_compact_aliases_generalize_to_multiple_missing_connectors(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            prediction = PredictionEngine(store, base_dir=directory)
            settings = config.validate({"languages": ["en"], "accent_correction": False})
            try:
                store.record_event("en", "import", {"w": {"state-of-the-art": 70}})
                candidates = prediction.corrections("stateoftheart", [], ["en"], settings)
                self.assertEqual(candidates[0]["word"], "state-of-the-art")
                self.assertEqual(candidates[0]["why"], "contraction")
            finally:
                prediction.close()
                store.close()
