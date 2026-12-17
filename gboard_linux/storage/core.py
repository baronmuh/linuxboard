from __future__ import annotations

from .common import *  # noqa: F401,F403
from .queries import QueryMixin
from .ledger import LedgerMixin
from .languages import LanguageMixin
from .datasets import DatasetMixin


class PersonalStore(QueryMixin, LedgerMixin, LanguageMixin, DatasetMixin):
    def __init__(self, path: str | Path | None = None, create: bool = True):
        self.path = Path(path) if path else paths.db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not create and not self.path.exists():
            self.path = Path(":memory:")
        self.con = _connect(self.path)
        self._in_tx = False
        if create:
            self._init_schema()
        self._secure_files()
        self._blocked_cache: dict[str, set[str]] = {}
        self._manual_cache: dict[str, set[str]] = {}
        self._cache_rev = -1
        self.session_id = random.randint(1, 2**31 - 1)


    def _secure_files(self) -> None:
        if str(self.path) == ":memory:":
            return
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            try:
                if p.exists():
                    os.chmod(p, 0o600)
            except OSError:
                pass


    def _init_schema(self) -> None:
        self.con.executescript(_SCHEMA)
        cur = self.con.execute("SELECT value FROM meta WHERE key='schema_version'")
        row = cur.fetchone()
        ver = int(row["value"]) if row else 0
        if ver < SCHEMA_VERSION:
            self.con.execute("BEGIN IMMEDIATE")
            cols = {r[1] for r in self.con.execute("PRAGMA table_info(events)")}
            if "dataset_id" not in cols:
                self.con.execute("ALTER TABLE events ADD COLUMN dataset_id INTEGER")
            if "updated_at" not in cols:
                self.con.execute("ALTER TABLE events ADD COLUMN updated_at INTEGER")
            if "session" not in cols:
                self.con.execute("ALTER TABLE events ADD COLUMN session INTEGER DEFAULT 0")
            dcols = {r[1] for r in self.con.execute("PRAGMA table_info(datasets)")}
            if "words_learned" not in dcols:
                self.con.execute("ALTER TABLE datasets ADD COLUMN words_learned INTEGER DEFAULT 0")
            if "ngrams_learned" not in dcols:
                self.con.execute("ALTER TABLE datasets ADD COLUMN ngrams_learned INTEGER DEFAULT 0")
            wcols = {r[1] for r in self.con.execute("PRAGMA table_info(words)")}
            if "caps_count" not in wcols:
                self.con.execute("ALTER TABLE words ADD COLUMN caps_count INTEGER NOT NULL DEFAULT 0")
            if "corpus_count" not in wcols:
                self.con.execute("ALTER TABLE words ADD COLUMN corpus_count INTEGER NOT NULL DEFAULT 0")
            self.con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
            self.con.execute("COMMIT")


    @contextmanager
    def transaction(self, immediate: bool = True):
        if self._in_tx:
            yield self.con
            return
        self.con.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        self._in_tx = True
        try:
            yield self.con
            self.con.execute("COMMIT")
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        finally:
            self._in_tx = False


    def close(self) -> None:
        try:
            self.con.close()
        except Exception:
            pass


    def data_version(self) -> int:
        row = self.con.execute("PRAGMA data_version").fetchone()
        return int(row[0]) if row else 0


    def invalidate_caches(self) -> None:
        self._blocked_cache.clear()
        self._manual_cache.clear()
        self._cache_rev = self.data_version()

