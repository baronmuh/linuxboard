import tempfile
import unittest
from pathlib import Path

from linuxboard.importer import import_text_file
from linuxboard.store import PersonalStore


class ExactDatasetRemovalTests(unittest.TestCase):
    def test_dataset_removal_preserves_learning_whose_rollback_history_was_pruned(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            store = PersonalStore(directory_path / "personal.db")
            try:
                store.record_event("en", "typing", {"w": {"shared": 2}, "n": [[2, "a", "shared", 2]],
                                                    "a": [["one", "shared", 2]], "k": {"shared": [1, 2]},
                                                    "s": {"words": 2}, "c": [["shard", "shared", 1]],
                                                    "r": [["shard", "shared", 1]]}, ts=100)
                store.prune_history(1, now=100000)
                self.assertEqual(store.summary("en")["typing_events"], 0)
                corpus_path = directory_path / "corpus.txt"
                corpus_path.write_text("One a shared topic. A shared topic.", encoding="utf-8")
                dataset = import_text_file(corpus_path, "en", store, timestamp=200000)
                store.remove_dataset(dataset["dataset_id"])
                self.assertEqual(store.word_counts("en", "shared"), (0, 2))
                self.assertEqual(store.word_case_stats("en", "shared"), (1, 2))
                self.assertEqual(store.next_word_counts("en", 2, "a")[0][:3], ("shared", 0, 2))
                self.assertEqual(store.associations_after("en", "one")[0]["learn_count"], 2)
                self.assertEqual(store.correction_bias("en", "shard", "shared"), (1, 0))
                self.assertTrue(store.deliberate_rejection_for_wrong(["en"], "shard"))
                self.assertEqual(store.style_counts("en")["words"], 2)
                self.assertEqual(store.word_counts("en", "topic"), (0, 0))
            finally:
                store.close()

    def test_removing_import_preserves_casing_only_typed_learning(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            store = PersonalStore(directory_path / "personal.db")
            try:
                store.record_event("en", "typing", {"k": {"example": [1, 1]}}, ts=100)
                corpus_path = directory_path / "corpus.txt"
                corpus_path.write_text("Example text.", encoding="utf-8")
                dataset = import_text_file(corpus_path, "en", store, timestamp=200)
                store.remove_dataset(dataset["dataset_id"])
                self.assertEqual(store.word_counts("en", "example"), (0, 0))
                self.assertEqual(store.word_case_stats("en", "example"), (1, 1))
                store.forget_recent(since_ts=100, until_ts=100)
                self.assertIsNone(store.word_row("en", "example"))
            finally:
                store.close()

    def test_corrupt_dataset_event_does_not_silently_delete_training_history(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            store = PersonalStore(directory_path / "personal.db")
            try:
                corpus_path = directory_path / "corpus.txt"
                corpus_path.write_text("Example text.", encoding="utf-8")
                dataset = import_text_file(corpus_path, "en", store)
                store.con.execute("UPDATE events SET payload=? WHERE dataset_id=?", (b"corrupt", dataset["dataset_id"]))
                with self.assertRaises(ValueError):
                    store.remove_dataset(dataset["dataset_id"])
                self.assertEqual(store.word_counts("en", "example"), (1, 0))
                self.assertEqual(len(store.list_datasets()), 1)
            finally:
                store.close()


class ConcurrentDatasetRemovalTests(unittest.TestCase):
    def test_removed_running_dataset_cannot_write_or_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "personal.db"
            import_store = PersonalStore(database_path)
            removal_store = PersonalStore(database_path)
            try:
                import_store.ensure_language("en")
                dataset_id = import_store.create_dataset("import.txt", "import.txt", "en")
                import_store.record_event("en", "import", {"w": {"imported": 1}}, dataset_id=dataset_id)
                removal_store.remove_dataset(dataset_id)
                with self.assertRaises(KeyError):
                    import_store.record_event("en", "import", {"w": {"orphan": 1}}, dataset_id=dataset_id)
                with self.assertRaises(KeyError):
                    import_store.finish_dataset(dataset_id, 10, 2, 2, 0)
                self.assertEqual(import_store.word_counts("en", "imported"), (0, 0))
                self.assertEqual(import_store.word_counts("en", "orphan"), (0, 0))
                self.assertEqual(import_store.list_datasets(), [])
                self.assertEqual(import_store.con.execute("SELECT COUNT(*) FROM events WHERE dataset_id=?", (dataset_id,)).fetchone()[0], 0)
            finally:
                removal_store.close()
                import_store.close()

    def test_import_reports_removal_by_another_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            import_store = PersonalStore(directory_path / "personal.db")
            removal_store = PersonalStore(directory_path / "personal.db")
            corpus_path = directory_path / "corpus.txt"
            corpus_path.write_text("temporary learning from a removed corpus. " * 300, encoding="utf-8")
            removed_datasets = []
            def remove_after_batch(progress):
                if progress["stage"] == "importing" and not removed_datasets:
                    dataset_id = removal_store.list_datasets()[0]["id"]
                    removal_store.remove_dataset(dataset_id)
                    removed_datasets.append(dataset_id)
            try:
                with self.assertRaises(KeyError):
                    import_text_file(corpus_path, "en", import_store, batch_tokens=10, progress=remove_after_batch)
                self.assertTrue(removed_datasets)
                self.assertEqual(import_store.list_datasets(), [])
                self.assertEqual(import_store.word_counts("en", "temporary"), (0, 0))
                self.assertEqual(import_store.summary("en")["words"], 0)
            finally:
                removal_store.close()
                import_store.close()
