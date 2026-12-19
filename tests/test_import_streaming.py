import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linuxboard.importer import import_text_file
from linuxboard.store import PersonalStore
from linuxboard.tokenizer import tokenize


class StreamingImportTests(unittest.TestCase):
    def test_import_preserves_tokenization_across_utf8_and_connector_boundaries(self):
        text = "Caf\u0065\u0301 l'élève state-of-the-art. Another phrase with café. "
        expected_words = {}
        for word, _capitalized in tokenize(text):
            expected_words[word] = expected_words.get(word, 0) + 1
        for chunk_bytes in (2, 4, 7, 11, 19):
            with self.subTest(chunk_bytes=chunk_bytes), tempfile.TemporaryDirectory() as directory:
                directory_path = Path(directory)
                store = PersonalStore(directory_path / "personal.db")
                try:
                    source = directory_path / "corpus.txt"
                    source.write_text(text, encoding="utf-8")
                    store.ensure_language("fr", continuous=0)
                    with patch("linuxboard.importer.CHUNK_BYTES", chunk_bytes):
                        result = import_text_file(source, "fr", store)
                    actual_words = {row["word"]: row["import_count"] for row in store.con.execute(
                        "SELECT word, import_count FROM words WHERE lang='fr'")}
                    self.assertEqual(actual_words, expected_words)
                    self.assertEqual(result["tokens"], sum(expected_words.values()))
                    self.assertEqual(store.next_word_counts("fr", 2, "café")[0][0], "</s>")
                finally:
                    store.close()

    def test_oversized_tokens_never_produce_truncated_vocabulary(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            source = directory_path / "corpus.txt"
            source.write_text("before " + "x" * 10000 + " after", encoding="utf-8")
            store = PersonalStore(directory_path / "personal.db")
            try:
                with patch("linuxboard.importer.CHUNK_BYTES", 17):
                    result = import_text_file(source, "en", store)
                self.assertEqual(result["tokens"], 2)
                self.assertEqual(store.unigram_total("en"), (2, 0))
                self.assertEqual(store.word_counts("en", "before"), (1, 0))
                self.assertEqual(store.word_counts("en", "after"), (1, 0))
            finally:
                store.close()

    def test_continuous_script_preserves_graphemes_across_chunk_boundaries(self):
        text = "नमस्ते你好世界日本語।hello-world日本語"
        expected = {}
        for word, _capitalized in tokenize(text, mode="continuous"):
            expected[word] = expected.get(word, 0) + 1
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            source = directory_path / "corpus.txt"
            source.write_text(text, encoding="utf-8")
            store = PersonalStore(directory_path / "personal.db")
            try:
                store.ensure_language("hi", continuous=1)
                with patch("linuxboard.importer.CHUNK_BYTES", 5):
                    import_text_file(source, "hi", store)
                actual = {row["word"]: row["import_count"] for row in store.con.execute(
                    "SELECT word, import_count FROM words WHERE lang='hi'")}
                self.assertEqual(actual, expected)
            finally:
                store.close()

    def test_language_code_and_epoch_timestamp_are_preserved_consistently(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            source = directory_path / "corpus.txt"
            source.write_text("An example sentence.", encoding="utf-8")
            store = PersonalStore(directory_path / "personal.db")
            try:
                result = import_text_file(source, "en_US", store, timestamp=0)
                self.assertEqual(result["lang"], "en-us")
                self.assertEqual(store.word_counts("en-us", "example"), (1, 0))
                self.assertEqual(store.con.execute("SELECT ts FROM events").fetchone()[0], 0)
            finally:
                store.close()
