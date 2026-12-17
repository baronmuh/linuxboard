from __future__ import annotations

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
            self.con.execute(
                "UPDATE datasets SET bytes=?, tokens=?, words_learned=?, ngrams_learned=?, status=?, error=? WHERE id=?",
                (bytes_, tokens, words_learned, ngrams_learned, status, error, dataset_id))


    def list_datasets(self) -> list[dict]:
        rows = self.con.execute("SELECT * FROM datasets ORDER BY imported_at DESC, id DESC").fetchall()
        return [dict(r) for r in rows]


    def remove_dataset(self, dataset_id: int, progress: Callable | None = None) -> dict:
        ds = self.con.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not ds:
            raise KeyError(f"dataset {dataset_id} not found")
        lang = ds["lang"]
        with self.transaction():
            removed_events = self.con.execute(
                "SELECT COUNT(*) FROM events WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
            self.con.execute("DELETE FROM events WHERE dataset_id=?", (dataset_id,))
            self.con.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
            self.con.execute("DELETE FROM words WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM ngrams WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM assoc WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM corrections WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM correction_rejections WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM style WHERE lang=?", (lang,))
            rows = self.con.execute(
                "SELECT ts, lang, source, payload FROM events WHERE lang=? ORDER BY ts ASC, id ASC", (lang,)).fetchall()
            total = len(rows)
            for i, ev in enumerate(rows):
                p = decode_payload(ev["payload"])
                self._apply_payload(lang, p, ev["source"], int(ev["ts"]))
                if progress and (i % 25 == 0 or i == total - 1):
                    progress(i + 1, total)
        self.invalidate_caches()
        return {"dataset": dataset_id, "lang": lang, "events": int(removed_events),
                "events_replayed": len(rows)}


    def export_to(self, dest: str | Path) -> None:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        if tmp.exists():
            tmp.unlink()
        target = sqlite3.connect(str(tmp))
        try:
            self.con.backup(target)
            target.commit()
        finally:
            target.close()
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(dest)
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass


    def import_from(self, source: str | Path) -> dict:
        source = Path(source)
        if not source.exists():
            raise FileNotFoundError(source)
        try:
            if source.resolve() == self.path.resolve():
                raise ValueError("cannot import the personal model into itself")
        except OSError:
            pass
        src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"words", "ngrams", "events"} <= tables:
                raise ValueError("not a Gboard for Linux personal model")
            src.backup(self.con)
        finally:
            src.close()
        self._init_schema()
        self.invalidate_caches()
        return self.summary()

