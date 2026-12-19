import itertools
import tempfile
import unittest
from pathlib import Path

from linuxboard.storage.lexicon import _SingleEditLexicon
from linuxboard.store import PersonalStore


class SingleEditLexiconTests(unittest.TestCase):
    def test_index_matches_exhaustive_edits_for_every_short_word(self):
        alphabet = "abc"
        vocabulary = {"".join(characters) for length in range(1, 5)
                      for characters in itertools.product(alphabet, repeat=length)}
        lexicon = _SingleEditLexicon(vocabulary)
        for typed_word in vocabulary:
            expected = {}
            for position in range(len(typed_word)):
                before, after = typed_word[:position], typed_word[position + 1:]
                expected[before + after] = 0.85
                for character in alphabet:
                    expected[before + character + after] = 1.0
                if position + 1 < len(typed_word):
                    expected[before + typed_word[position + 1] + typed_word[position]
                             + typed_word[position + 2:]] = 0.7
            for position in range(len(typed_word) + 1):
                for character in alphabet:
                    expected[typed_word[:position] + character + typed_word[position:]] = 0.9
            expected.pop(typed_word, None)
            expected = {word: cost for word, cost in expected.items() if word in vocabulary}
            self.assertEqual(lexicon.candidates(typed_word), expected, typed_word)

    def test_unicode_graphemes_are_atomic_and_unrelated_words_are_excluded(self):
        lexicon = _SingleEditLexicon(["किताब", "कताब", "ताकि", "किसान", "한글", "글한"])
        self.assertEqual(lexicon.candidates("कताब")["किताब"], 1.0)
        self.assertNotIn("किसान", lexicon.candidates("कताब"))
        self.assertEqual(lexicon.candidates("한글")["글한"], 0.7)

    def test_index_tracks_learning_forgetting_manual_vocabulary_and_external_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "personal.db"
            store = PersonalStore(database_path)
            external_store = PersonalStore(database_path)
            try:
                store.record_event("en", "typing", {"w": {"planet": 2}}, ts=100)
                self.assertIn("planet", store._personal_lexicon("en").candidates("plnet"))
                store.record_event("en", "typing", {"w": {"planer": 1}}, ts=200)
                self.assertIn("planer", store._personal_lexicon("en").candidates("plner"))
                store.add_manual_word("en", "planner")
                self.assertIn("planner", store._personal_lexicon("en").candidates("plnner"))
                store.remove_manual_word("en", "planner")
                self.assertNotIn("planner", store._personal_lexicon("en").candidates("plnner"))
                store.forget_recent(since_ts=200, until_ts=200)
                self.assertNotIn("planer", store._personal_lexicon("en").candidates("plner"))
                external_store.record_event("en", "typing", {"w": {"planted": 2}}, ts=300)
                self.assertIn("planted", store._personal_lexicon("en").candidates("plantd"))
                external_store.delete_words("en", ["planted"], block=False)
                self.assertNotIn("planted", store._personal_lexicon("en").candidates("plantd"))
            finally:
                external_store.close()
                store.close()

    def test_rolled_back_transaction_does_not_pollute_cached_vocabulary(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PersonalStore(Path(directory) / "personal.db")
            try:
                store._personal_lexicon("en")
                with self.assertRaises(RuntimeError):
                    with store.transaction():
                        store.record_event("en", "typing", {"w": {"planet": 1}})
                        self.assertIn("planet", store._personal_lexicon("en").candidates("plnet"))
                        raise RuntimeError("rollback")
                self.assertNotIn("planet", store._personal_lexicon("en").candidates("plnet"))
            finally:
                store.close()


class PersonalSpellingModelTests(unittest.TestCase):
    def test_incremental_spelling_matches_fresh_model_after_training_and_forgetting(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "personal.db"
            store = PersonalStore(database_path)
            try:
                store.record_event("fr", "import", {"w": {"énergie": 10, "énergique": 3}}, ts=100)
                model = store._personal_spelling_model("fr")
                original_probability = model.log_probability("énergétique")
                store.record_event("fr", "typing", {"w": {"énergétique": 20}}, ts=200)
                self.assertIs(model, store._personal_spelling_model("fr"))
                updated_probability = model.log_probability("énergétique")
                self.assertGreater(updated_probability, original_probability)
                fresh_store = PersonalStore(database_path)
                try:
                    fresh_model = fresh_store._personal_spelling_model("fr")
                    self.assertAlmostEqual(updated_probability, fresh_model.log_probability("énergétique"))
                finally:
                    fresh_store.close()
                store.forget_recent(since_ts=200, until_ts=200)
                self.assertAlmostEqual(original_probability,
                                       store._personal_spelling_model("fr").log_probability("énergétique"))
            finally:
                store.close()

    def test_external_retraining_invalidates_model_even_with_same_vocabulary_size(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "personal.db"
            store = PersonalStore(database_path)
            external_store = PersonalStore(database_path)
            try:
                store.record_event("en", "import", {"w": {"writing": 10, "reading": 1}})
                original_model = store._personal_spelling_model("en")
                external_store.record_event("en", "typing", {"w": {"reading": 100}})
                updated_model = store._personal_spelling_model("en")
                self.assertIsNot(original_model, updated_model)
                self.assertGreater(updated_model.log_probability("reading"),
                                   original_model.log_probability("reading"))
            finally:
                external_store.close()
                store.close()
