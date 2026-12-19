from __future__ import annotations

import tempfile

from .common import *  # noqa: F401,F403


class DatasetMixin:
    def create_dataset(self, name: str, path: str, lang: str) -> int:
        with self.transaction():
            cur = self.con.execute(
                "INSERT INTO datasets(name,path,lang,imported_at,status) VALUES(?,?,?,?,'running')",
                (name, path, lang, int(time.time())))
        return cur.lastrowid


    def finish_dataset(self, dataset_id: int, bytes_: int, tokens: int, words_learned: int,
                       ngrams_learned: int, status: str = "done", error: str | None = None) -> None:
        with self.transaction():
            updated_dataset = self.con.execute(
                "UPDATE datasets SET bytes=?, tokens=?, words_learned=?, ngrams_learned=?, status=?, error=? WHERE id=?",
                (bytes_, tokens, words_learned, ngrams_learned, status, error, dataset_id))
            if updated_dataset.rowcount == 0:
                raise KeyError(f"dataset {dataset_id} is no longer available")


    def list_datasets(self) -> list[dict]:
        rows = self.con.execute("SELECT * FROM datasets ORDER BY imported_at DESC, id DESC").fetchall()
        return [dict(r) for r in rows]


    def remove_dataset(self, dataset_id: int, progress: Callable | None = None) -> dict:
        with self.transaction():
            dataset = self.con.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if dataset is None:
                raise KeyError(f"dataset {dataset_id} not found")
            result = self._reverse_events_locked(["dataset_id=?"], [dataset_id], progress=progress)
            self.con.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
        self.invalidate_caches()
        return {"dataset": dataset_id, "lang": dataset["lang"], "events": result["events"],
                "events_replayed": 0}


    def _same_model_file(self, path: Path) -> bool:
        if path.resolve() == self.path.resolve():
            return True
        return path.exists() and self.path.exists() and path.samefile(self.path)


    def export_to(self, dest: str | Path) -> None:
        destination = Path(dest)
        if self._same_model_file(destination):
            raise ValueError("cannot export the personal model into itself")
        if self._in_tx:
            raise ValueError("cannot export during a learning transaction")
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".linuxboard-export-", suffix=".db",
                                                        dir=destination.parent)
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        try:
            target = sqlite3.connect(str(temporary_path))
            try:
                self.con.backup(target)
            finally:
                target.close()
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)


    @staticmethod
    def _model_table_columns(connection) -> dict[str, set[str]]:
        table_names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name: {row[1] for row in connection.execute("SELECT * FROM pragma_table_info(?)", (name,))}
                for name in table_names}


    def import_from(self, source: str | Path) -> dict:
        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        if self._same_model_file(source_path):
            raise ValueError("cannot import the personal model into itself")
        if self._in_tx:
            raise ValueError("cannot import during a learning transaction")
        from .core import PersonalStore
        with tempfile.TemporaryDirectory(prefix=".linuxboard-import-", dir=self.path.parent) as directory:
            staged_store = PersonalStore(Path(directory) / "personal.db")
            try:
                required_columns = self._model_table_columns(staged_store.con)
                source_connection = sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)
                try:
                    source_tables = self._model_table_columns(source_connection)
                    if not {"words", "ngrams", "events"} <= source_tables.keys():
                        raise ValueError("not a LinuxBoard personal model")
                    if source_connection.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
                        raise ValueError("unsupported personal model database objects")
                    if source_connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise ValueError("corrupted LinuxBoard personal model")
                    source_connection.backup(staged_store.con)
                finally:
                    source_connection.close()
                staged_store._init_schema()
                version = staged_store.con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
                if int(version[0]) != SCHEMA_VERSION:
                    raise ValueError("unsupported personal model schema version")
                staged_columns = self._model_table_columns(staged_store.con)
                if any(not columns <= staged_columns.get(table, set()) for table, columns in required_columns.items()):
                    raise ValueError("incomplete LinuxBoard personal model schema")
                summary = staged_store.summary()
                staged_store.con.backup(self.con)
            finally:
                staged_store.close()
        self.invalidate_caches()
        self._secure_files()
        return summary
