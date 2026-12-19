import sqlite3
import tempfile
import unittest
from pathlib import Path

from linuxboard.store import PersonalStore


class ModelTransferSafetyTests(unittest.TestCase):
    def test_incomplete_database_never_replaces_existing_learning(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PersonalStore(root / "personal.db")
            try:
                store.record_event("en", "typing", {"w": {"keepsake": 7}})
                invalid_source = root / "incomplete.db"
                database = sqlite3.connect(invalid_source)
                database.executescript("CREATE TABLE words(word TEXT); CREATE TABLE ngrams(word TEXT); CREATE TABLE events(payload BLOB);")
                database.close()
                with self.assertRaises((ValueError, sqlite3.DatabaseError)):
                    store.import_from(invalid_source)
                self.assertEqual(store.word_counts("en", "keepsake"), (0, 7))
                self.assertEqual(store.summary("en")["typing_events"], 1)
            finally:
                store.close()

    def test_future_schema_and_unexpected_triggers_are_rejected_without_data_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PersonalStore(root / "personal.db")
            source = PersonalStore(root / "source.db")
            try:
                store.record_event("en", "typing", {"w": {"keepsake": 7}})
                source.con.execute("UPDATE meta SET value='999' WHERE key='schema_version'")
                with self.assertRaisesRegex(ValueError, "schema version"):
                    store.import_from(source.path)
                self.assertEqual(store.word_counts("en", "keepsake"), (0, 7))
                source.con.execute("UPDATE meta SET value='6' WHERE key='schema_version'")
                source.con.execute("CREATE TRIGGER destructive AFTER INSERT ON words BEGIN DELETE FROM words; END")
                with self.assertRaisesRegex(ValueError, "database objects"):
                    store.import_from(source.path)
                self.assertEqual(store.word_counts("en", "keepsake"), (0, 7))
            finally:
                source.close()
                store.close()

    def test_export_and_import_support_literal_uri_characters_in_file_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = PersonalStore(root / "personal.db")
            try:
                store.record_event("en", "typing", {"w": {"keepsake": 7}})
                destination = root / "model #1?.db"
                store.export_to(destination)
                self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
                store.record_event("en", "typing", {"w": {"different": 1}})
                store.import_from(destination)
                self.assertEqual(store.word_counts("en", "keepsake"), (0, 7))
                self.assertEqual(store.word_counts("en", "different"), (0, 0))
                with self.assertRaises(ValueError):
                    store.export_to(store.path)
                with self.assertRaises(ValueError):
                    store.import_from(store.path)
            finally:
                store.close()
