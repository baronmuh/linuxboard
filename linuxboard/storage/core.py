from __future__ import annotations

from .common import *  # noqa: F401,F403
from .queries import QueryMixin
from .ledger import LedgerMixin
from .languages import LanguageMixin
from .datasets import DatasetMixin
from .lexicon import _SingleEditLexicon
from .spelling import _PersonalSpellingModel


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
        self._lexicon_cache: dict[str, _SingleEditLexicon] = {}
        self._spelling_cache: dict[str, _PersonalSpellingModel] = {}
        self._lexicon_data_version = -1
        self._unigram_totals_cache: dict[str, tuple[int, int]] = {}
        self._unigram_totals_revision = (-1, -1)
        self._mutation_revision = 0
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
        self._unigram_totals_cache.clear()
        self._lexicon_cache.clear()
        self._spelling_cache.clear()
        try:
            self.con.close()
        except Exception:
            pass


    def data_version(self) -> int:
        row = self.con.execute("PRAGMA data_version").fetchone()
        return int(row[0]) if row else 0


    def _refresh_lexical_caches(self) -> None:
        data_version = self.data_version()
        if data_version != self._lexicon_data_version:
            self._lexicon_cache.clear()
            self._spelling_cache.clear()
            self._lexicon_data_version = data_version


    def _personal_lexicon(self, lang: str) -> _SingleEditLexicon:
        self._refresh_lexical_caches()
        lexicon = self._lexicon_cache.get(lang)
        if lexicon is None or self._in_tx:
            learned_words = self.con.execute(
                "SELECT word FROM words WHERE lang=? AND import_count+learn_count>0 "
                "UNION SELECT word FROM manual_words WHERE lang=?", (lang, lang))
            lexicon = _SingleEditLexicon(row[0] for row in learned_words)
            if not self._in_tx:
                self._lexicon_cache[lang] = lexicon
        return lexicon


    def _personal_spelling_model(self, lang: str) -> _PersonalSpellingModel:
        self._refresh_lexical_caches()
        model = self._spelling_cache.get(lang)
        if model is None or self._in_tx:
            word_counts = self.con.execute(
                "SELECT word, import_count+learn_count FROM words "
                "WHERE lang=? AND import_count+learn_count>0", (lang,))
            model = _PersonalSpellingModel(word_counts)
            if not self._in_tx:
                self._spelling_cache[lang] = model
        return model


    def _update_lexical_models(self, lang: str, word_deltas: dict[str, int]) -> None:
        if not word_deltas:
            return
        if self._in_tx or any(delta < 0 for delta in word_deltas.values()):
            self._lexicon_cache.pop(lang, None)
            self._spelling_cache.pop(lang, None)
            return
        lexicon = self._lexicon_cache.get(lang)
        if lexicon is not None:
            lexicon.add_words(word for word, delta in word_deltas.items() if delta > 0)
        model = self._spelling_cache.get(lang)
        if model is not None:
            model.observe(word_deltas.items())


    def _update_unigram_totals(self, lang: str, source: str, word_deltas: dict[str, int],
                               previous_total_changes: int) -> None:
        if self._in_tx or previous_total_changes != self._unigram_totals_revision[0]:
            self._unigram_totals_cache.clear()
            return
        totals = self._unigram_totals_cache.get(lang)
        if totals is not None:
            imported_count, learned_count = totals
            delta = sum(word_deltas.values())
            if source == "import":
                imported_count += delta
            else:
                learned_count += delta
            self._unigram_totals_cache[lang] = (imported_count, learned_count)
        self._unigram_totals_revision = (self.con.total_changes, self._unigram_totals_revision[1])


    def invalidate_caches(self) -> None:
        self._mutation_revision += 1
        self._unigram_totals_cache.clear()
        self._lexicon_cache.clear()
        self._spelling_cache.clear()
        self._blocked_cache.clear()
        self._manual_cache.clear()
        self._cache_rev = self.data_version()

