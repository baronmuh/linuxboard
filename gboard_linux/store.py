"""Personal language model: SQLite store with a reversible learning ledger.

Design notes
------------
* The bundled base dictionaries/models are read-only.  Everything the user
  teaches the assistant lives in ``personal.db`` and can be deleted, exported or
  rolled back without touching the standard dictionary.
* Every learning commit is stored twice: as materialised counters (fast reads)
  and as a small delta record in ``events`` (fast, exact rollback).  No raw
  sentences or typing transcripts are stored; an event only carries the model
  keys and count changes it produced.
* Imported datasets are recorded as ``source='import'`` events tied to their
  dataset.  Time-based forgetting can reverse typing and import batches inside
  the selected window; removing a dataset removes its events and replays the
  remaining events for that language to rebuild exact statistics.
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
import time
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable

from . import paths

SCHEMA_VERSION = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS words(
    lang TEXT NOT NULL, word TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    first_seen INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    caps_count INTEGER NOT NULL DEFAULT 0,
    corpus_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS words_lang_last ON words(lang, last_used);
CREATE TABLE IF NOT EXISTS ngrams(
    lang TEXT NOT NULL, ord INTEGER NOT NULL, ctx TEXT NOT NULL, word TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, ord, ctx, word)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ngrams_word ON ngrams(lang, word);
CREATE TABLE IF NOT EXISTS assoc(
    lang TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    import_count INTEGER NOT NULL DEFAULT 0,
    learn_count INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, a, b)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS assoc_b ON assoc(lang, b);
CREATE TABLE IF NOT EXISTS corrections(
    lang TEXT NOT NULL, wrong TEXT NOT NULL, right TEXT NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, wrong, right)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS corrections_right ON corrections(lang, right);
CREATE TABLE IF NOT EXISTS blocked(
    lang TEXT NOT NULL, word TEXT NOT NULL, added_at INTEGER NOT NULL,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS manual_words(
    lang TEXT NOT NULL, word TEXT NOT NULL, added_at INTEGER NOT NULL,
    PRIMARY KEY(lang, word)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    lang TEXT NOT NULL,
    source TEXT NOT NULL,
    session INTEGER NOT NULL DEFAULT 0,
    dataset_id INTEGER,
    updated_at INTEGER,
    payload BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_lang_ts ON events(lang, ts);
CREATE INDEX IF NOT EXISTS events_dataset ON events(dataset_id);
CREATE TABLE IF NOT EXISTS datasets(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, path TEXT NOT NULL, lang TEXT NOT NULL,
    bytes INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
    words_learned INTEGER NOT NULL DEFAULT 0,
    ngrams_learned INTEGER NOT NULL DEFAULT 0,
    imported_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'done',
    error TEXT
);
CREATE TABLE IF NOT EXISTS style(
    lang TEXT NOT NULL, key TEXT NOT NULL, value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(lang, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS style_lang ON style(lang);
CREATE TABLE IF NOT EXISTS languages(
    lang TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    script TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'auto',
    continuous INTEGER NOT NULL DEFAULT -1,
    notes TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
"""


def _connect(path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=10.0, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=8000")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-8000")  # ~8 MB page cache per connection
    return con


def encode_payload(payload: dict) -> bytes:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > 240:
        return b"\x01" + zlib.compress(raw, 6)
    return b"\x00" + raw


def decode_payload(blob: bytes) -> dict:
    if not blob:
        return {}
    if blob[0:1] == b"\x01":
        return json.loads(zlib.decompress(blob[1:]).decode("utf-8"))
    return json.loads(blob[1:].decode("utf-8"))


# Payload shape (all deltas are positive integers):
#   w: {word: delta}
#   n: [[ord, ctx, word, delta], ...]
#   a: [[a, b, delta], ...]
#   c: [[wrong, right, delta], ...]      # +1 accepted, -1 rejected at commit
#   s: {style_key: delta}
#   k: {word: [caps_delta, corpus_delta]} # learned casing observations
def merge_payload(dst: dict, src: dict) -> None:
    w = dst.setdefault("w", {})
    for k, v in src.get("w", {}).items():
        w[k] = w.get(k, 0) + v
    n = dst.setdefault("n", {})
    for o, c, x, v in src.get("n", []):
        key = (o, c, x)
        n[key] = n.get(key, 0) + v
    a = dst.setdefault("a", {})
    for x, y, v in src.get("a", []):
        key = (x, y)
        a[key] = a.get(key, 0) + v
    c = dst.setdefault("c", {})
    for x, y, v in src.get("c", []):
        key = (x, y)
        c[key] = c.get(key, 0) + v
    s = dst.setdefault("s", {})
    for k, v in src.get("s", {}).items():
        s[k] = s.get(k, 0) + v
    kd = dst.setdefault("k", {})
    for word, pair in src.get("k", {}).items():
        cur = kd.get(word, [0, 0])
        kd[word] = [cur[0] + int(pair[0]), cur[1] + int(pair[1])]


def finalize_payload(p: dict) -> dict:
    """Convert internal dict form to the compact serialisable form."""
    out: dict[str, Any] = {}
    if p.get("w"):
        out["w"] = p["w"]
    n = p.get("n")
    if isinstance(n, dict):
        out["n"] = [[o, c, x, v] for (o, c, x), v in n.items()]
    elif n:
        out["n"] = [[o, c, x, v] for o, c, x, v in n]
    a = p.get("a")
    if isinstance(a, dict):
        out["a"] = [[x, y, v] for (x, y), v in a.items()]
    elif a:
        out["a"] = [[x, y, v] for x, y, v in a]
    c = p.get("c")
    if isinstance(c, dict):
        out["c"] = [[x, y, v] for (x, y), v in c.items()]
    elif c:
        out["c"] = [[x, y, v] for x, y, v in c]
    if p.get("s"):
        out["s"] = p["s"]
    k = p.get("k")
    if k:
        if isinstance(k, dict):
            out["k"] = {w: [int(v[0]), int(v[1])] for w, v in k.items() if int(v[0]) or int(v[1])}
        else:
            out["k"] = [[w, int(v[0]), int(v[1])] for w, v in k if int(v[0]) or int(v[1])]
    return out


class PersonalStore:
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
        """Personal language data is private: owner read/write only."""
        if str(self.path) == ":memory:":
            return
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            try:
                if p.exists():
                    os.chmod(p, 0o600)
            except OSError:
                pass

    # ------------------------------------------------------------------ schema
    def _init_schema(self) -> None:
        self.con.executescript(_SCHEMA)
        cur = self.con.execute("SELECT value FROM meta WHERE key='schema_version'")
        row = cur.fetchone()
        ver = int(row["value"]) if row else 0
        if ver < SCHEMA_VERSION:
            self.con.execute("BEGIN IMMEDIATE")
            # Additive migrations for early development databases.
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

    # ------------------------------------------------------------- transactions
    @contextmanager
    def transaction(self, immediate: bool = True):
        """Re-entrant transaction context.  Nested uses join the outer tx."""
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

    # ---------------------------------------------------------------- caches
    def blocked_set(self, lang: str) -> set[str]:
        rv = self.data_version()
        if self._cache_rev != rv:
            self._blocked_cache.clear()
            self._manual_cache.clear()
            self._cache_rev = rv
        s = self._blocked_cache.get(lang)
        if s is None:
            s = {r["word"] for r in self.con.execute("SELECT word FROM blocked WHERE lang=?", (lang,))}
            self._blocked_cache[lang] = s
        return set(s)

    def manual_set(self, lang: str) -> set[str]:
        self.blocked_set(lang)  # refresh co-caches
        s = self._manual_cache.get(lang)
        if s is None:
            s = {r["word"] for r in self.con.execute("SELECT word FROM manual_words WHERE lang=?", (lang,))}
            self._manual_cache[lang] = s
        return set(s)

    def invalidate_caches(self) -> None:
        self._blocked_cache.clear()
        self._manual_cache.clear()
        self._cache_rev = self.data_version()

    # ------------------------------------------------------------ basic reads
    def word_row(self, lang: str, word: str):
        return self.con.execute(
            "SELECT word, import_count, learn_count, first_seen, last_used FROM words WHERE lang=? AND word=?",
            (lang, word)).fetchone()

    def word_counts(self, lang: str, word: str) -> tuple[int, int]:
        r = self.word_row(lang, word)
        if not r:
            return 0, 0
        return int(r["import_count"]), int(r["learn_count"])

    def word_case_stats(self, lang: str, word: str) -> tuple[int, int]:
        r = self.con.execute(
            "SELECT caps_count, corpus_count FROM words WHERE lang=? AND word=?",
            (lang, word)).fetchone()
        if not r:
            return 0, 0
        return int(r["caps_count"]), int(r["corpus_count"])

    def words_case_batch(self, lang: str, words: Iterable[str]) -> dict[str, tuple[int, int]]:
        words = list(words)
        out: dict[str, tuple[int, int]] = {}
        for i in range(0, len(words), 400):
            chunk = words[i:i + 400]
            q = ",".join("?" * len(chunk))
            for r in self.con.execute(
                    f"SELECT word, caps_count, corpus_count FROM words WHERE lang=? AND word IN ({q})",
                    (lang, *chunk)):
                out[r["word"]] = (int(r["caps_count"]), int(r["corpus_count"]))
        return out

    def top_words(self, lang: str, limit: int = 80) -> list[tuple[str, float]]:
        """Top learned/imported words by weighted frequency (for LM smoothing)."""
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used FROM words WHERE lang=? "
            "AND (import_count+learn_count)>0 ORDER BY (import_count+learn_count) DESC LIMIT ?",
            (lang, int(limit))).fetchall()
        return [(r["word"], float(int(r["import_count"]) + int(r["learn_count"]))) for r in rows]

    def unigram_total(self, lang: str) -> tuple[int, int]:
        r = self.con.execute(
            "SELECT COALESCE(SUM(import_count),0) AS imp, COALESCE(SUM(learn_count),0) AS lrn "
            "FROM words WHERE lang=?", (lang,)).fetchone()
        return (int(r["imp"]), int(r["lrn"])) if r else (0, 0)

    def prefix_words(self, lang: str, prefix: str, limit: int = 4000) -> list[tuple[str, int, int, int]]:
        """Return (word, import_count, learn_count, last_used) for words with prefix."""
        hi = prefix + "\uffff"
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used FROM words "
            "WHERE lang=? AND word>=? AND word<? LIMIT ?",
            (lang, prefix, hi, limit)).fetchall()
        out = [(r["word"], int(r["import_count"]), int(r["learn_count"]), int(r["last_used"])) for r in rows]
        seen = {r[0] for r in out}
        for w in self.manual_set(lang):
            if w.startswith(prefix) and w not in seen:
                out.append((w, 0, 0, 0))
        return out

    def words_counts_batch(self, lang: str, words: Iterable[str]) -> dict[str, tuple[int, int, int]]:
        """Return {word: (import, learn, last_used)} for the given words."""
        words = list(words)
        out: dict[str, tuple[int, int, int]] = {}
        # SQLite max variables: chunk safely.
        for i in range(0, len(words), 400):
            chunk = words[i:i + 400]
            q = ",".join("?" * len(chunk))
            for r in self.con.execute(
                    f"SELECT word, import_count, learn_count, last_used FROM words WHERE lang=? AND word IN ({q})",
                    (lang, *chunk)):
                out[r["word"]] = (int(r["import_count"]), int(r["learn_count"]), int(r["last_used"]))
        return out

    def next_word_counts(self, lang: str, ord_: int, ctx: str, limit: int = 40):
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used FROM ngrams "
            "WHERE lang=? AND ord=? AND ctx=? ORDER BY (import_count+learn_count) DESC LIMIT ?",
            (lang, ord_, ctx, limit)).fetchall()
        return [(r["word"], int(r["import_count"]), int(r["learn_count"]), int(r["last_used"])) for r in rows]

    def next_word_counts_total(self, lang: str, ord_: int, ctx: str) -> float:
        r = self.con.execute(
            "SELECT COALESCE(SUM(import_count+learn_count),0) FROM ngrams WHERE lang=? AND ord=? AND ctx=?",
            (lang, ord_, ctx)).fetchone()
        return float(r[0]) if r else 0.0

    def next_word_totals(self, lang: str, ord_: int, ctx: str) -> tuple[int, int]:
        """Return separate (import_total, learn_total) for weighted scoring."""
        r = self.con.execute(
            "SELECT COALESCE(SUM(import_count),0) AS imp, COALESCE(SUM(learn_count),0) AS lrn "
            "FROM ngrams WHERE lang=? AND ord=? AND ctx=?", (lang, ord_, ctx)).fetchone()
        if not r:
            return 0, 0
        return int(r["imp"]), int(r["lrn"])

    def next_word_distribution(self, lang: str, ord_: int, ctx: str, limit: int = 48):
        """Return (rows, imp_total, learn_total) for a context in one query.

        Each row is (word, import_count, learn_count, last_used).  Window sums
        compute the full-context totals before LIMIT is applied.
        """
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used, "
            "SUM(import_count) OVER () AS imp_total, SUM(learn_count) OVER () AS learn_total "
            "FROM ngrams WHERE lang=? AND ord=? AND ctx=? "
            "ORDER BY (import_count+learn_count) DESC LIMIT ?",
            (lang, ord_, ctx, int(limit))).fetchall()
        if not rows:
            return [], 0, 0
        out = [(r["word"], int(r["import_count"]), int(r["learn_count"]), int(r["last_used"])) for r in rows]
        return out, int(rows[0]["imp_total"] or 0), int(rows[0]["learn_total"] or 0)

    def associations_after(self, lang: str, a: str, limit: int = 25):
        return self.con.execute(
            "SELECT b, import_count, learn_count FROM assoc WHERE lang=? AND a=? "
            "ORDER BY (import_count+learn_count) DESC LIMIT ?", (lang, a, int(limit))).fetchall()

    def correction_bias(self, lang: str, wrong: str, right: str) -> tuple[int, int]:
        r = self.con.execute(
            "SELECT accepted, rejected FROM corrections WHERE lang=? AND wrong=? AND right=?",
            (lang, wrong, right)).fetchone()
        if not r:
            return 0, 0
        return int(r["accepted"]), int(r["rejected"])

    def correction_bias_batch(self, lang: str, wrong: str, rights: Iterable[str]) -> dict[str, tuple[int, int]]:
        rights = list(rights)
        out: dict[str, tuple[int, int]] = {}
        for i in range(0, len(rights), 400):
            chunk = rights[i:i + 400]
            q = ",".join("?" * len(chunk))
            for r in self.con.execute(
                    f"SELECT right, accepted, rejected FROM corrections WHERE lang=? AND wrong=? AND right IN ({q})",
                    (lang, wrong, *chunk)):
                out[r["right"]] = (int(r["accepted"]), int(r["rejected"]))
        return out

    def style_counts(self, lang: str) -> dict[str, int]:
        return {r["key"]: int(r["value"]) for r in self.con.execute("SELECT key, value FROM style WHERE lang=?", (lang,))}

    def manual_words(self, lang: str) -> list[str]:
        return sorted(self.manual_set(lang))

    # ------------------------------------------------------------ event apply
    def _apply_word_delta(self, lang: str, word: str, delta: int, source: str,
                          ts: int, first_seen: int | None = None, last_used: int | None = None) -> None:
        col = "import_count" if source == "import" else "learn_count"
        if delta == 0:
            return
        fs = first_seen if first_seen is not None else ts
        lu = last_used if last_used is not None else ts
        self.con.execute(
            f"INSERT INTO words(lang,word,import_count,learn_count,first_seen,last_used) VALUES(?,?,?,?,?,?) "
            f"ON CONFLICT(lang,word) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(words.last_used, excluded.last_used), "
            f"first_seen=MIN(CASE WHEN words.first_seen=0 THEN excluded.first_seen ELSE words.first_seen END, excluded.first_seen)",
            (lang, word, delta if source == "import" else 0, delta if source != "import" else 0, fs, lu))

    def _apply_ngram_delta(self, lang: str, ord_: int, ctx: str, word: str, delta: int,
                           source: str, ts: int, last_used: int | None = None) -> None:
        col = "import_count" if source == "import" else "learn_count"
        lu = last_used if last_used is not None else ts
        self.con.execute(
            f"INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
            f"ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(ngrams.last_used, excluded.last_used)",
            (lang, ord_, ctx, word, delta if source == "import" else 0, delta if source != "import" else 0, lu))

    def _apply_assoc_delta(self, lang: str, a: str, b: str, delta: int, source: str, ts: int) -> None:
        col = "import_count" if source == "import" else "learn_count"
        self.con.execute(
            f"INSERT INTO assoc(lang,a,b,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?) "
            f"ON CONFLICT(lang,a,b) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(assoc.last_used, excluded.last_used)",
            (lang, a, b, delta if source == "import" else 0, delta if source != "import" else 0, ts))

    def _apply_payload(self, lang: str, payload: dict, source: str, ts: int) -> None:
        """Apply a materialised delta payload using bulk statements (executemany).

        Used for typing commits, dataset imports and ledger replay; bulk
        binding keeps large imports fast without changing the data model.
        """
        con = self.con
        is_import = source == "import"
        words = payload.get("w", {})
        if words:
            rows = [(lang, w, d if is_import else 0, 0 if is_import else d, ts, ts) for w, d in words.items()]
            con.executemany(
                "INSERT INTO words(lang,word,import_count,learn_count,first_seen,last_used) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,word) DO UPDATE SET import_count=words.import_count+excluded.import_count, "
                "learn_count=words.learn_count+excluded.learn_count, "
                "last_used=MAX(words.last_used, excluded.last_used), "
                "first_seen=CASE WHEN words.first_seen=0 THEN excluded.first_seen "
                "WHEN excluded.first_seen=0 THEN words.first_seen ELSE MIN(words.first_seen, excluded.first_seen) END",
                rows)
        ng = payload.get("n", [])
        if ng:
            if is_import:
                con.executemany(
                    "INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET import_count=ngrams.import_count+excluded.import_count, "
                    "learn_count=ngrams.learn_count+excluded.learn_count, "
                    "last_used=MAX(ngrams.last_used, excluded.last_used)",
                    ((lang, int(o), c, x, int(d), 0, ts) for o, c, x, d in ng))
            else:
                con.executemany(
                    "INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET import_count=ngrams.import_count+excluded.import_count, "
                    "learn_count=ngrams.learn_count+excluded.learn_count, "
                    "last_used=MAX(ngrams.last_used, excluded.last_used)",
                    ((lang, int(o), c, x, 0, int(d), ts) for o, c, x, d in ng))
        assoc = payload.get("a", [])
        if assoc:
            if is_import:
                assoc_iter = ((lang, a, b, int(d), 0, ts) for a, b, d in assoc)
            else:
                assoc_iter = ((lang, a, b, 0, int(d), ts) for a, b, d in assoc)
            con.executemany(
                "INSERT INTO assoc(lang,a,b,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,a,b) DO UPDATE SET import_count=assoc.import_count+excluded.import_count, "
                "learn_count=assoc.learn_count+excluded.learn_count, "
                "last_used=MAX(assoc.last_used, excluded.last_used)",
                assoc_iter)
        corr = payload.get("c", [])
        if corr:
            rows = [(lang, wrong, right, int(d) if int(d) > 0 else 0, -int(d) if int(d) < 0 else 0, ts)
                    for wrong, right, d in corr]
            con.executemany(
                "INSERT INTO corrections(lang,wrong,right,accepted,rejected,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,wrong,right) DO UPDATE SET accepted=corrections.accepted+excluded.accepted, "
                "rejected=corrections.rejected+excluded.rejected, updated_at=excluded.updated_at",
                rows)
        style = payload.get("s", {})
        if style:
            rows = [(lang, k, int(d)) for k, d in style.items()]
            con.executemany(
                "INSERT INTO style(lang,key,value) VALUES(?,?,?) "
                "ON CONFLICT(lang,key) DO UPDATE SET value=style.value+excluded.value",
                rows)
        case = payload.get("k")
        if case:
            if isinstance(case, dict):
                items = case.items()
            else:
                items = ((row[0], [row[1], row[2]]) for row in case)
            rows = [(lang, w, int(pair[0]), int(pair[1])) for w, pair in items]
            con.executemany(
                "INSERT INTO words(lang,word,caps_count,corpus_count) VALUES(?,?,?,?) "
                "ON CONFLICT(lang,word) DO UPDATE SET "
                "caps_count=words.caps_count+excluded.caps_count, "
                "corpus_count=words.corpus_count+excluded.corpus_count", rows)

    def _apply_correction_delta(self, lang: str, wrong: str, right: str, delta: int, ts: int) -> None:
        if delta == 0:
            return
        acc = delta if delta > 0 else 0
        rej = -delta if delta < 0 else 0
        self.con.execute(
            "INSERT INTO corrections(lang,wrong,right,accepted,rejected,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(lang,wrong,right) DO UPDATE SET accepted=accepted+excluded.accepted, "
            "rejected=rejected+excluded.rejected, updated_at=excluded.updated_at",
            (lang, wrong, right, acc, rej, ts))

    def record_event(self, lang: str, source: str, payload: dict, ts: int | None = None,
                     dataset_id: int | None = None, session: int | None = None) -> int:
        """Apply a payload to materialised tables and append it to the ledger."""
        ts = int(time.time() if ts is None else ts)
        payload = finalize_payload(payload)
        with self.transaction():
            self._apply_payload(lang, payload, source, ts)
            cur = self.con.execute(
                "INSERT INTO events(ts,lang,source,session,dataset_id,payload) VALUES(?,?,?,?,?,?)",
                (ts, lang, source, session if session is not None else self.session_id, dataset_id, encode_payload(payload)))
        return cur.lastrowid

    # --------------------------------------------------------------- learning
    def apply_typing_update(self, lang: str, payload: dict, ts: int | None = None) -> int:
        """Record one committed word's learning.  Returns event id."""
        return self.record_event(lang, "typing", payload, ts=ts, session=self.session_id)

    # --------------------------------------------------------------- rollback
    def count_events_since(self, since_ts: int, until_ts: int | None = None) -> tuple[int, int]:
        until_ts = int(time.time() if until_ts is None else until_ts)
        row = self.con.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(payload)),0) AS b FROM events "
            "WHERE source='typing' AND ts>=? AND ts<=?", (since_ts, until_ts)).fetchone()
        return int(row["n"]), int(row["b"])

    def forget_recent(self, seconds: float | None = None, since_ts: int | None = None,
                      until_ts: int | None = None, lang: str | None = None,
                      include_import: bool = True) -> dict:
        """Reverse learning recorded in a time window (typing and imports).

        Materialised counters receive the exact inverse of every recorded
        delta.  Rows whose both counts fall to zero are removed; rows that also
        contain older imported counts are kept with the surviving part.  When
        every event of an imported dataset falls inside the window, the dataset
        record is removed as well; knowledge older than the window is untouched.

        Events are aggregated by key before touching the materialised tables,
        so rolling back a large import window executes a bounded number of
        statements instead of one per individual delta.
        """
        if seconds is None and since_ts is None:
            raise ValueError("either seconds or since_ts is required")
        now = int(time.time())
        until_ts = now if until_ts is None else int(until_ts)
        since_ts = int(now - float(seconds)) if since_ts is None else int(since_ts)
        if since_ts > until_ts:
            since_ts, until_ts = until_ts, since_ts

        ids: list[int] = []
        events_reverted = 0
        deltas_removed = 0
        touched_datasets: set[int] = set()
        imp_w: dict[tuple[str, str], int] = {}
        learn_w: dict[tuple[str, str], int] = {}
        imp_n: dict[tuple[str, int, str, str], int] = {}
        learn_n: dict[tuple[str, int, str, str], int] = {}
        imp_a: dict[tuple[str, str, str], int] = {}
        learn_a: dict[tuple[str, str, str], int] = {}
        case_removed: dict[tuple[str, str], list[int]] = {}
        corr_acc: dict[tuple[str, str, str], int] = {}
        corr_rej: dict[tuple[str, str, str], int] = {}
        style_rem: dict[tuple[str, str], int] = {}
        touched_w: set[tuple[str, str]] = set()
        touched_n: set[tuple[str, int, str, str]] = set()
        touched_a: set[tuple[str, str, str]] = set()
        touched_s: set[tuple[str, str]] = set()

        with self.transaction():
            where = ["ts>=?", "ts<=?"]
            args: list[Any] = [since_ts, until_ts]
            if not include_import:
                where.append("source='typing'")
            if lang:
                where.append("lang=?")
                args.append(lang)
            rows = self.con.execute(
                "SELECT id, ts, lang, source, payload, dataset_id FROM events WHERE "
                + " AND ".join(where) + " ORDER BY id", args).fetchall()
            for ev in rows:
                try:
                    payload = decode_payload(ev["payload"])
                except Exception:
                    continue
                ids.append(ev["id"])
                events_reverted += 1
                l = ev["lang"]
                if ev["dataset_id"] is not None:
                    touched_datasets.add(int(ev["dataset_id"]))
                is_import = ev["source"] == "import"
                target_w = imp_w if is_import else learn_w
                target_n = imp_n if is_import else learn_n
                target_a = imp_a if is_import else learn_a
                for w, d in payload.get("w", {}).items():
                    target_w[(l, w)] = target_w.get((l, w), 0) + int(d)
                    touched_w.add((l, w))
                    deltas_removed += 1
                for o, c, x, d in payload.get("n", []):
                    key = (l, int(o), c, x)
                    target_n[key] = target_n.get(key, 0) + int(d)
                    touched_n.add(key)
                    deltas_removed += 1
                for a, b, d in payload.get("a", []):
                    key = (l, a, b)
                    target_a[key] = target_a.get(key, 0) + int(d)
                    touched_a.add(key)
                    deltas_removed += 1
                for wrong, right, d in payload.get("c", []):
                    key = (l, wrong, right)
                    d = int(d)
                    if d >= 0:
                        corr_acc[key] = corr_acc.get(key, 0) + d
                    else:
                        corr_rej[key] = corr_rej.get(key, 0) - d
                for k, d in payload.get("s", {}).items():
                    key = (l, k)
                    style_rem[key] = style_rem.get(key, 0) + int(d)
                    touched_s.add(key)
                case = payload.get("k")
                if case:
                    citems = case.items() if isinstance(case, dict) else (
                        (row[0], [row[1], row[2]]) for row in case)
                    for w, pair in citems:
                        cur = case_removed.setdefault((l, w), [0, 0])
                        cur[0] += int(pair[0])
                        cur[1] += int(pair[1])

            self._reverse_word_deltas(imp_w, learn_w)
            self._reverse_case_deltas(case_removed)
            self._reverse_ngram_deltas(imp_n, learn_n)
            self._reverse_assoc_deltas(imp_a, learn_a)
            self._reverse_correction_deltas(corr_acc, corr_rej)
            self._reverse_style_deltas(style_rem)

            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                self.con.executemany("DELETE FROM events WHERE id=?", [(x,) for x in chunk])
            for did in touched_datasets:
                left = self.con.execute("SELECT COUNT(*) FROM events WHERE dataset_id=?", (did,)).fetchone()[0]
                if int(left) == 0:
                    self.con.execute("DELETE FROM datasets WHERE id=?", (did,))
            self._refresh_last_used_locked(touched_w, touched_n, touched_a)
        self.invalidate_caches()
        return {
            "events": events_reverted,
            "deltas": deltas_removed,
            "since": since_ts,
            "until": until_ts,
            "seconds": max(0, until_ts - since_ts),
            "words": len(touched_w),
            "ngrams": len(touched_n),
            "associations": len(touched_a),
            "corrections": len({(l, w, r) for (l, w, r) in list(corr_acc) + list(corr_rej)}),
            "style": len(touched_s),
            "datasets": len(touched_datasets),
        }

    @staticmethod
    def _chunks(items: list, size: int):
        for i in range(0, len(items), size):
            yield items[i:i + size]

    def _reverse_word_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        by_lang: dict[str, list[str]] = {}
        for l, w in keys:
            by_lang.setdefault(l, []).append(w)
        for l, words in by_lang.items():
            for chunk in self._chunks(words, 400):
                q = ",".join("?" * len(chunk))
                rows = {r["word"]: r for r in self.con.execute(
                    f"SELECT word, import_count, learn_count FROM words WHERE lang=? AND word IN ({q})",
                    (l, *chunk))}
                updates, deletes, zero = [], [], []
                for w in chunk:
                    r = rows.get(w)
                    if r is None:
                        continue
                    ni = max(0, int(r["import_count"]) - imp.get((l, w), 0))
                    nl = max(0, int(r["learn_count"]) - learn.get((l, w), 0))
                    if ni == 0 and nl == 0 and not self._is_manual(l, w):
                        deletes.append((l, w))
                    elif ni == 0 and nl == 0:
                        zero.append((0, 0, l, w))
                    else:
                        updates.append((ni, nl, l, w))
                if updates:
                    self.con.executemany(
                        "UPDATE words SET import_count=?, learn_count=? WHERE lang=? AND word=?", updates)
                if zero:
                    self.con.executemany(
                        "UPDATE words SET import_count=?, learn_count=? WHERE lang=? AND word=?", zero)
                if deletes:
                    self.con.executemany("DELETE FROM words WHERE lang=? AND word=?", deletes)

    def _reverse_case_deltas(self, removed: dict) -> None:
        if not removed:
            return
        updates = []
        for (l, w), (caps_d, corp_d) in removed.items():
            r = self.con.execute(
                "SELECT caps_count, corpus_count FROM words WHERE lang=? AND word=?",
                (l, w)).fetchone()
            if r is None:
                continue
            caps = max(0, int(r["caps_count"]) - int(caps_d))
            corp = max(0, int(r["corpus_count"]) - int(corp_d))
            updates.append((caps, corp, l, w))
        if updates:
            self.con.executemany(
                "UPDATE words SET caps_count=?, corpus_count=? WHERE lang=? AND word=?", updates)

    def _reverse_ngram_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        if not keys:
            return
        self.con.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _fw_ngrams("
            "lang TEXT NOT NULL, ord INTEGER NOT NULL, ctx TEXT NOT NULL, word TEXT NOT NULL, "
            "imp INTEGER NOT NULL, learn INTEGER NOT NULL, PRIMARY KEY(lang,ord,ctx,word)) WITHOUT ROWID")
        self.con.execute("DELETE FROM temp._fw_ngrams")
        self.con.executemany(
            "INSERT INTO temp._fw_ngrams(lang,ord,ctx,word,imp,learn) VALUES(?,?,?,?,?,?)",
            [(l, o, c, x, imp.get((l, o, c, x), 0), learn.get((l, o, c, x), 0))
             for (l, o, c, x) in keys])
        updates, deletes = [], []
        for r in self.con.execute(
                "SELECT n.lang, n.ord, n.ctx, n.word, n.import_count, n.learn_count, f.imp, f.learn "
                "FROM ngrams n JOIN temp._fw_ngrams f "
                "ON f.lang=n.lang AND f.ord=n.ord AND f.ctx=n.ctx AND f.word=n.word"):
            ni = max(0, int(r[4]) - int(r[6]))
            nl = max(0, int(r[5]) - int(r[7]))
            if ni == 0 and nl == 0:
                deletes.append((r[0], int(r[1]), r[2], r[3]))
            else:
                updates.append((ni, nl, r[0], int(r[1]), r[2], r[3]))
        if updates:
            self.con.executemany(
                "UPDATE ngrams SET import_count=?, learn_count=? WHERE lang=? AND ord=? AND ctx=? AND word=?",
                updates)
        if deletes:
            self.con.executemany(
                "DELETE FROM ngrams WHERE lang=? AND ord=? AND ctx=? AND word=?", deletes)
        self.con.execute("DROP TABLE temp._fw_ngrams")

    def _reverse_assoc_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        if not keys:
            return
        self.con.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _fw_assoc("
            "lang TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, "
            "imp INTEGER NOT NULL, learn INTEGER NOT NULL, PRIMARY KEY(lang,a,b)) WITHOUT ROWID")
        self.con.execute("DELETE FROM temp._fw_assoc")
        self.con.executemany(
            "INSERT INTO temp._fw_assoc(lang,a,b,imp,learn) VALUES(?,?,?,?,?)",
            [(l, a, b, imp.get((l, a, b), 0), learn.get((l, a, b), 0)) for (l, a, b) in keys])
        updates, deletes = [], []
        for r in self.con.execute(
                "SELECT s.lang, s.a, s.b, s.import_count, s.learn_count, f.imp, f.learn "
                "FROM assoc s JOIN temp._fw_assoc f ON f.lang=s.lang AND f.a=s.a AND f.b=s.b"):
            ni = max(0, int(r[3]) - int(r[5]))
            nl = max(0, int(r[4]) - int(r[6]))
            if ni == 0 and nl == 0:
                deletes.append((r[0], r[1], r[2]))
            else:
                updates.append((ni, nl, r[0], r[1], r[2]))
        if updates:
            self.con.executemany(
                "UPDATE assoc SET import_count=?, learn_count=? WHERE lang=? AND a=? AND b=?", updates)
        if deletes:
            self.con.executemany("DELETE FROM assoc WHERE lang=? AND a=? AND b=?", deletes)
        self.con.execute("DROP TABLE temp._fw_assoc")

    def _reverse_correction_deltas(self, acc_removed: dict, rej_removed: dict) -> None:
        keys = set(acc_removed) | set(rej_removed)
        by_lang: dict[str, list[tuple[str, str]]] = {}
        for l, wr, rt in keys:
            by_lang.setdefault(l, []).append((wr, rt))
        for l, items in by_lang.items():
            for chunk in self._chunks(items, 200):
                clauses = " OR ".join("(wrong=? AND right=?)" for _ in chunk)
                params = [l]
                for wr, rt in chunk:
                    params.extend([wr, rt])
                rows = {(r["wrong"], r["right"]): r for r in self.con.execute(
                    f"SELECT wrong, right, accepted, rejected FROM corrections WHERE lang=? AND ({clauses})",
                    params)}
                updates, deletes = [], []
                for wr, rt in chunk:
                    r = rows.get((wr, rt))
                    if r is None:
                        continue
                    key = (l, wr, rt)
                    acc = max(0, int(r["accepted"]) - acc_removed.get(key, 0))
                    rej = max(0, int(r["rejected"]) - rej_removed.get(key, 0))
                    if acc == 0 and rej == 0:
                        deletes.append((l, wr, rt))
                    else:
                        updates.append((acc, rej, l, wr, rt))
                if updates:
                    self.con.executemany(
                        "UPDATE corrections SET accepted=?, rejected=? WHERE lang=? AND wrong=? AND right=?",
                        updates)
                if deletes:
                    self.con.executemany("DELETE FROM corrections WHERE lang=? AND wrong=? AND right=?", deletes)

    def _reverse_style_deltas(self, removed: dict) -> None:
        by_lang: dict[str, list[tuple[str, int]]] = {}
        for (l, k), d in removed.items():
            by_lang.setdefault(l, []).append((k, d))
        for l, items in by_lang.items():
            updates = []
            for k, d in items:
                r = self.con.execute("SELECT value FROM style WHERE lang=? AND key=?", (l, k)).fetchone()
                if r is None:
                    continue
                nv = max(0, int(r["value"]) - d)
                if nv == 0:
                    self.con.execute("DELETE FROM style WHERE lang=? AND key=?", (l, k))
                else:
                    updates.append((nv, l, k))
            if updates:
                self.con.executemany("UPDATE style SET value=? WHERE lang=? AND key=?", updates)

    def _is_manual(self, lang: str, word: str) -> bool:
        row = self.con.execute("SELECT 1 FROM manual_words WHERE lang=? AND word=?", (lang, word)).fetchone()
        return bool(row)

    def _refresh_last_used_locked(self, touched_w, touched_n, touched_a) -> None:
        """Recompute last_used for touched survivors from the retained ledger."""
        if not (touched_w or touched_n or touched_a):
            return
        langs = {x[0] for x in touched_w} | {x[0] for x in touched_n} | {x[0] for x in touched_a}
        remaining_w = {k for k in touched_w}
        remaining_n = {k for k in touched_n}
        remaining_a = {k for k in touched_a}
        newest: dict[tuple, int] = {}
        for lang in langs:
            rows = self.con.execute(
                "SELECT ts, lang, payload FROM events WHERE lang=? ORDER BY ts DESC, id DESC", (lang,)).fetchall()
            wanted_w = {w for (l, w) in remaining_w if l == lang}
            wanted_n = {k for k in remaining_n if k[0] == lang}
            wanted_a = {k for k in remaining_a if k[0] == lang}
            for ev in rows:
                if not (wanted_w or wanted_n or wanted_a):
                    break
                ts = int(ev["ts"])
                try:
                    p = decode_payload(ev["payload"])
                except Exception:
                    continue
                if wanted_w:
                    for w in p.get("w", {}):
                        if w in wanted_w:
                            newest[(lang, w)] = ts
                            wanted_w.discard(w)
                if wanted_n:
                    for o, c, x, d in p.get("n", []):
                        key = (lang, int(o), c, x)
                        if key in wanted_n:
                            newest[key] = ts
                            wanted_n.discard(key)
                if wanted_a:
                    for a, b, d in p.get("a", []):
                        key = (lang, a, b)
                        if key in wanted_a:
                            newest[key] = ts
                            wanted_a.discard(key)
        for (lang, w), ts in [(k, v) for k, v in newest.items() if len(k) == 2]:
            cur = self.con.execute("SELECT last_used FROM words WHERE lang=? AND word=?", (lang, w)).fetchone()
            if cur is not None and int(cur["last_used"]) > ts:
                self.con.execute("UPDATE words SET last_used=? WHERE lang=? AND word=?", (ts, lang, w))
        for key, ts in newest.items():
            if len(key) == 4:
                _, o, c, x = key
                l = key[0]
                cur = self.con.execute("SELECT last_used FROM ngrams WHERE lang=? AND ord=? AND ctx=? AND word=?", (l, o, c, x)).fetchone()
                if cur is not None and int(cur["last_used"]) > ts:
                    self.con.execute("UPDATE ngrams SET last_used=? WHERE lang=? AND ord=? AND ctx=? AND word=?", (ts, l, o, c, x))
            elif len(key) == 3:
                l, a, b = key
                cur = self.con.execute("SELECT last_used FROM assoc WHERE lang=? AND a=? AND b=?", (l, a, b)).fetchone()
                if cur is not None and int(cur["last_used"]) > ts:
                    self.con.execute("UPDATE assoc SET last_used=? WHERE lang=? AND a=? AND b=?", (ts, l, a, b))

    # ----------------------------------------------------- word management API
    def _strip_events_for_words_locked(self, lang: str, words: set[str], ngram_filter=None) -> int:
        """Remove references to deleted words from the ledger, preserving
        rollback correctness for everything else."""
        rows = self.con.execute("SELECT id, source, payload FROM events WHERE lang=?", (lang,)).fetchall()
        removed = 0
        for ev in rows:
            try:
                p = decode_payload(ev["payload"])
            except Exception:
                continue
            changed = False
            w = p.get("w", {})
            for x in list(w):
                if x in words:
                    del w[x]
                    changed = True
            if "n" in p:
                new_n = []
                for o, c, x, d in p["n"]:
                    if x in words or (ngram_filter and ngram_filter(c)):
                        changed = True
                        continue
                    # remove contexts that mention any deleted word
                    if any(tok in words for tok in c.split(" ")):
                        changed = True
                        continue
                    new_n.append([o, c, x, d])
                p["n"] = new_n
            if "a" in p:
                new_a = [row for row in p["a"] if row[0] not in words and row[1] not in words]
                if len(new_a) != len(p["a"]):
                    changed = True
                p["a"] = new_a
            if "c" in p:
                new_c = [row for row in p["c"] if row[0] not in words and row[1] not in words]
                if len(new_c) != len(p["c"]):
                    changed = True
                p["c"] = new_c
            if "k" in p:
                kd = p.get("k")
                if isinstance(kd, dict):
                    new_k = {w: v for w, v in kd.items() if w not in words}
                else:
                    new_k = [row for row in kd if row[0] not in words]
                if len(new_k) != len(kd):
                    changed = True
                p["k"] = new_k
            if changed:
                if p.get("w") or p.get("n") or p.get("a") or p.get("c") or p.get("s") or p.get("k"):
                    self.con.execute("UPDATE events SET payload=? WHERE id=?", (encode_payload(finalize_payload(p)), ev["id"]))
                else:
                    self.con.execute("DELETE FROM events WHERE id=?", (ev["id"],))
                removed += 1
        return removed

    def _delete_word_rows_locked(self, lang: str, word: str) -> None:
        # words
        self.con.execute("DELETE FROM words WHERE lang=? AND word=?", (lang, word))
        # ngrams where word is prediction or part of context
        esc = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        self.con.execute(
            "DELETE FROM ngrams WHERE lang=? AND (word=? OR ctx=? OR ctx LIKE ? ESCAPE '\\' "
            "OR ctx LIKE ? ESCAPE '\\' OR ctx LIKE ? ESCAPE '\\')",
            (lang, word, word, esc + " %", "% " + esc, "% " + esc + " %"))
        self.con.execute("DELETE FROM assoc WHERE lang=? AND (a=? OR b=?)", (lang, word, word))
        self.con.execute("DELETE FROM corrections WHERE lang=? AND (wrong=? OR right=?)", (lang, word, word))

    @staticmethod
    def _norm_word(word: str) -> str:
        return str(word).strip().lower()

    def delete_words(self, lang: str, words: Iterable[str], block: bool = False) -> dict:
        """Permanently remove personalized data for the given words.

        The base dictionary is untouched.  Optionally prevents the words from
        being learned or suggested again (separate blocklist entry).
        """
        words = {self._norm_word(w) for w in words if w and self._norm_word(w)}
        if not words:
            return {"deleted": 0, "blocked": 0, "events_cleaned": 0}
        now = int(time.time())
        with self.transaction():
            ned = 0
            for w in words:
                was_manual = self._is_manual(lang, w)
                self._delete_word_rows_locked(lang, w)
                # manual dictionary entries are controlled separately; deleting
                # "learned statistics" must not silently erase an explicit word.
                if not was_manual:
                    self.con.execute("DELETE FROM manual_words WHERE lang=? AND word=?", (lang, w))
                if block:
                    self.con.execute(
                        "INSERT INTO blocked(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                        (lang, w, now))
                    ned += 1
            cleaned = self._strip_events_for_words_locked(lang, words)
        self.invalidate_caches()
        return {"deleted": len(words), "blocked": ned, "events_cleaned": cleaned}

    def reset_word_statistics(self, lang: str, word: str) -> bool:
        word = self._norm_word(word)
        if not self.word_row(lang, word):
            return False
        self.delete_words(lang, [word], block=False)
        return True

    def block_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        if not word:
            return
        with self.transaction():
            self.con.execute(
                "INSERT INTO blocked(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                (lang, word, int(time.time())))
        self.invalidate_caches()

    def unblock_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        with self.transaction():
            self.con.execute("DELETE FROM blocked WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()

    def add_manual_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        if not word:
            return
        with self.transaction():
            self.con.execute(
                "INSERT INTO manual_words(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                (lang, word, int(time.time())))
            self.con.execute("DELETE FROM blocked WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()

    def remove_manual_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        with self.transaction():
            self.con.execute("DELETE FROM manual_words WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()

    # ----------------------------------------------------------- style / stats
    # ------------------------------------------------------ language registry
    def ensure_language(self, lang: str, name: str = "", script: str = "",
                        direction: str = "auto", continuous: int = -1) -> None:
        """Register a language profile without touching any learned data."""
        if not lang:
            return
        now = int(time.time())
        with self.transaction():
            self.con.execute(
                "INSERT INTO languages(lang,name,script,direction,continuous,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(lang) DO UPDATE SET "
                "name=CASE WHEN excluded.name!='' THEN excluded.name ELSE languages.name END, "
                "script=CASE WHEN excluded.script!='' THEN excluded.script ELSE languages.script END, "
                "direction=CASE WHEN excluded.direction!='auto' THEN excluded.direction ELSE languages.direction END, "
                "continuous=CASE WHEN excluded.continuous!=-1 THEN excluded.continuous ELSE languages.continuous END, "
                "updated_at=excluded.updated_at",
                (lang, name or "", script or "", direction or "auto", int(continuous), now, now))

    def update_language(self, lang: str, name: str | None = None, script: str | None = None,
                        direction: str | None = None, continuous: int | None = None,
                        notes: str | None = None) -> None:
        cur = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        if cur is None:
            self.ensure_language(lang)
            cur = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        now = int(time.time())
        with self.transaction():
            self.con.execute(
                "UPDATE languages SET name=?, script=?, direction=?, continuous=?, notes=?, updated_at=? WHERE lang=?",
                (cur["name"] if name is None else name,
                 cur["script"] if script is None else script,
                 cur["direction"] if direction is None else direction,
                 int(cur["continuous"]) if continuous is None else int(continuous),
                 cur["notes"] if notes is None else notes, now, lang))

    def language_meta(self, lang: str) -> dict:
        row = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        if row is not None:
            return dict(row)
        return {"lang": lang, "name": "", "script": "", "direction": "auto", "continuous": -1,
                "notes": "", "created_at": 0, "updated_at": 0}

    def language_mode(self, lang: str) -> str:
        """Return the learned/configured tokenization mode: ``word`` or ``continuous``.

        A user override in the language profile wins.  Otherwise the mode is
        derived from corpus statistics: writing systems that rarely use
        horizontal spaces and whose whitespace chunks contain long letter runs
        are tokenized as grapheme clusters.
        """
        meta = self.language_meta(lang)
        if int(meta.get("continuous", -1)) == 1:
            return "continuous"
        if int(meta.get("continuous", -1)) == 0:
            return "word"
        st = self.style_counts(lang)
        chunks = st.get("chunks", 0)
        long_chunks = st.get("long_chunks", 0)
        spaces = st.get("space_chars", 0)
        letters = st.get("letter_chars", 0)
        cased = st.get("cased_chars", 0)
        if chunks >= 15 and letters >= 200:
            if long_chunks / max(1, chunks) >= 0.45 and spaces / max(1, letters) < 0.08:
                return "continuous"
            return "word"
        # Small datasets: use script casing + spacing evidence.
        if letters >= 10 and cased == 0:
            if spaces == 0:
                return "continuous"
            if spaces / max(1, letters) < 0.05 and letters / max(1, chunks) >= 5.0:
                return "continuous"
        return "word"

    def is_continuous(self, lang: str) -> bool:
        return self.language_mode(lang) == "continuous"

    def language_profile(self, lang: str) -> dict:
        meta = self.language_meta(lang)
        st = self.style_counts(lang)
        meta = dict(meta)
        meta["mode"] = self.language_mode(lang)
        meta["stats"] = st
        return meta

    def list_languages(self) -> list[dict]:
        """All languages with metadata or learned data (no hardcoded language list)."""
        found: dict[str, dict] = {}
        for row in self.con.execute("SELECT * FROM languages"):
            found[row["lang"]] = dict(row)
        for table in ("words", "ngrams", "datasets", "events", "style", "manual_words", "blocked"):
            try:
                for row in self.con.execute(f"SELECT DISTINCT lang FROM {table} WHERE lang IS NOT NULL AND lang!=''"):
                    l = row["lang"]
                    if l not in found:
                        found[l] = {"lang": l, "name": "", "script": "", "direction": "auto",
                                    "continuous": -1, "notes": "", "created_at": 0, "updated_at": 0}
            except Exception:
                pass
        out = []
        for lang, meta in found.items():
            item = dict(meta)
            try:
                item["summary"] = self.summary(lang)
                item["datasets"] = self.con.execute(
                    "SELECT COUNT(*) FROM datasets WHERE lang=?", (lang,)).fetchone()[0]
                item["profile"] = self.language_profile(lang)
            except Exception:
                item["summary"] = {}
                item["datasets"] = 0
            out.append(item)
        out.sort(key=lambda x: (x["lang"] != "en", x["lang"]))
        return out

    def vocabulary_chars(self, lang: str, limit: int = 4000) -> list[str]:
        """Grapheme/character inventory learned from the personal vocabulary."""
        from .tokenizer import graphemes, is_letter, CONNECTORS
        seen: dict[str, float] = {}
        rows = self.con.execute(
            "SELECT word, import_count+learn_count AS c FROM words WHERE lang=? "
            "AND (import_count+learn_count)>0 ORDER BY c DESC LIMIT ?", (lang, int(limit))).fetchall()
        for r in rows:
            c = float(r["c"] or 1)
            for g in graphemes(r["word"]):
                if g and (is_letter(g[0]) or g[0] in CONNECTORS):
                    seen[g] = seen.get(g, 0.0) + c
        return [g for g, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]

    def delete_language(self, lang: str) -> dict:
        """Permanently delete every learned statistic and dataset for a language."""
        counts = {}
        with self.transaction():
            for table in ("words", "ngrams", "assoc", "corrections", "blocked", "manual_words",
                          "style", "events", "datasets"):
                counts[table] = self.con.execute(f"DELETE FROM {table} WHERE lang=?", (lang,)).rowcount
            counts["language"] = self.con.execute("DELETE FROM languages WHERE lang=?", (lang,)).rowcount
        self.invalidate_caches()
        return counts

    def summary(self, lang: str | None = None) -> dict:
        if lang:
            wc = self.con.execute("SELECT COUNT(*) FROM words WHERE lang=? AND (import_count+learn_count)>0", (lang,)).fetchone()[0]
            nc = self.con.execute("SELECT COUNT(*) FROM ngrams WHERE lang=? AND (import_count+learn_count)>0", (lang,)).fetchone()[0]
            ec = self.con.execute("SELECT COUNT(*) FROM events WHERE lang=? AND source='typing'", (lang,)).fetchone()[0]
            ic = self.con.execute("SELECT COUNT(*) FROM events WHERE lang=? AND source='import'", (lang,)).fetchone()[0]
            mc = self.con.execute("SELECT COUNT(*) FROM manual_words WHERE lang=?", (lang,)).fetchone()[0]
            bc = self.con.execute("SELECT COUNT(*) FROM blocked WHERE lang=?", (lang,)).fetchone()[0]
        else:
            wc = self.con.execute("SELECT COUNT(*) FROM words WHERE (import_count+learn_count)>0").fetchone()[0]
            nc = self.con.execute("SELECT COUNT(*) FROM ngrams WHERE (import_count+learn_count)>0").fetchone()[0]
            ec = self.con.execute("SELECT COUNT(*) FROM events WHERE source='typing'").fetchone()[0]
            ic = self.con.execute("SELECT COUNT(*) FROM events WHERE source='import'").fetchone()[0]
            mc = self.con.execute("SELECT COUNT(*) FROM manual_words").fetchone()[0]
            bc = self.con.execute("SELECT COUNT(*) FROM blocked").fetchone()[0]
        return {"words": wc, "ngrams": nc, "typing_events": ec, "import_events": ic,
                "manual_words": mc, "blocked_words": bc}

    def search_vocabulary(self, query: str = "", lang: str = "", sort: str = "recent",
                          limit: int = 200, offset: int = 0) -> list[dict]:
        """Search learned + imported + manual words for the vocabulary manager."""
        limit = max(1, min(5000, int(limit)))
        offset = max(0, int(offset))
        order = {
            "recent": "last_used DESC, total DESC, word ASC",
            "frequency": "total DESC, word ASC",
            "alpha": "word ASC",
            "learned": "learn_count DESC, word ASC",
        }.get(sort, "last_used DESC, total DESC, word ASC")
        q = (query or "").strip().lower()
        params: list[Any] = []
        where = []
        if lang:
            where.append("lang=?")
            params.append(lang)
        if q:
            where.append("word LIKE ? ESCAPE '\\'")
            params.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        sql = f"""
        SELECT * FROM (
            SELECT w.lang AS lang, w.word AS word,
                   (w.import_count + w.learn_count) AS total,
                   w.import_count AS import_count, w.learn_count AS learn_count,
                   w.last_used AS last_used,
                   CASE WHEN m.word IS NOT NULL THEN 1 ELSE 0 END AS manual,
                   CASE WHEN b.word IS NOT NULL THEN 1 ELSE 0 END AS blocked
            FROM words w
            LEFT JOIN manual_words m ON m.lang=w.lang AND m.word=w.word
            LEFT JOIN blocked b ON b.lang=w.lang AND b.word=w.word
            UNION ALL
            SELECT m.lang AS lang, m.word AS word, 0 AS total, 0 AS import_count, 0 AS learn_count,
                   0 AS last_used, 1 AS manual,
                   CASE WHEN b.word IS NOT NULL THEN 1 ELSE 0 END AS blocked
            FROM manual_words m
            LEFT JOIN blocked b ON b.lang=m.lang AND b.word=m.word
            LEFT JOIN words w ON w.lang=m.lang AND w.word=m.word
            WHERE w.word IS NULL
            UNION ALL
            SELECT b.lang AS lang, b.word AS word, 0 AS total, 0 AS import_count, 0 AS learn_count,
                   0 AS last_used, 0 AS manual, 1 AS blocked
            FROM blocked b
            LEFT JOIN words w ON w.lang=b.lang AND w.word=b.word
            LEFT JOIN manual_words m ON m.lang=b.lang AND m.word=b.word
            WHERE w.word IS NULL AND m.word IS NULL
        ) {where_sql}
        ORDER BY {order} LIMIT ? OFFSET ?
        """
        rows = self.con.execute(sql, (*params, limit, offset)).fetchall()
        out = []
        for r in rows:
            out.append({
                "lang": r["lang"], "word": r["word"], "total": int(r["total"]),
                "import_count": int(r["import_count"]), "learn_count": int(r["learn_count"]),
                "last_used": int(r["last_used"]), "manual": bool(r["manual"]), "blocked": bool(r["blocked"]),
            })
        return out

    def vocabulary_count(self, query: str = "", lang: str = "") -> int:
        q = (query or "").strip().lower()
        params: list[Any] = []
        where = []
        if lang:
            where.append("lang=?")
            params.append(lang)
        if q:
            where.append("word LIKE ? ESCAPE '\\'")
            params.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        wsql = ("WHERE " + " AND ".join(where)) if where else ""
        a = self.con.execute(f"SELECT COUNT(*) FROM words {wsql}", params).fetchone()[0]
        # manual-only entries
        extra_where = [w.replace("lang", "m.lang").replace("word", "m.word") for w in where]
        extra_sql = ("WHERE " + " AND ".join(extra_where)) if extra_where else ""
        b = self.con.execute(
            f"SELECT COUNT(*) FROM manual_words m LEFT JOIN words w ON w.lang=m.lang AND w.word=m.word "
            f"{'WHERE ' if not extra_sql else extra_sql + ' AND '} w.word IS NULL", params).fetchone()[0]
        c_where = [w.replace("lang", "b.lang").replace("word", "b.word") for w in where]
        c_sql = " AND ".join(c_where) if c_where else "1=1"
        c = self.con.execute(
            "SELECT COUNT(*) FROM blocked b "
            "LEFT JOIN words w ON w.lang=b.lang AND w.word=b.word "
            "LEFT JOIN manual_words m ON m.lang=b.lang AND m.word=b.word "
            f"WHERE w.word IS NULL AND m.word IS NULL AND {c_sql}", params).fetchone()[0]
        return int(a) + int(b) + int(c)

    # --------------------------------------------------------------- datasets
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
        """Remove a dataset and rebuild exact statistics from remaining events.

        Import batches and typing events both live in the ledger, so the rebuild
        is a deterministic replay and does not need the original .txt file.
        """
        ds = self.con.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not ds:
            raise KeyError(f"dataset {dataset_id} not found")
        lang = ds["lang"]
        with self.transaction():
            removed_events = self.con.execute(
                "SELECT COUNT(*) FROM events WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
            self.con.execute("DELETE FROM events WHERE dataset_id=?", (dataset_id,))
            self.con.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
            # Clear materialised tables for this language, keep manual/blocked.
            self.con.execute("DELETE FROM words WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM ngrams WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM assoc WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM corrections WHERE lang=?", (lang,))
            self.con.execute("DELETE FROM style WHERE lang=?", (lang,))
            # Replay all remaining events for the language in chronological order.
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

    # ---------------------------------------------------------- export/import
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
        # Validate the file is one of our databases.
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

    def reset_learning(self, keep_manual: bool = True, keep_blocked: bool = True) -> None:
        with self.transaction():
            self.con.execute("DELETE FROM words")
            self.con.execute("DELETE FROM ngrams")
            self.con.execute("DELETE FROM assoc")
            self.con.execute("DELETE FROM corrections")
            self.con.execute("DELETE FROM style")
            self.con.execute("DELETE FROM events")
            self.con.execute("DELETE FROM datasets")
            if not keep_manual:
                self.con.execute("DELETE FROM manual_words")
            if not keep_blocked:
                self.con.execute("DELETE FROM blocked")
        self.invalidate_caches()

    def prune_history(self, days: int, now: int | None = None) -> int:
        """Drop typing ledger entries older than the retention window.

        Counts stay materialised; only the ability to roll back that far is
        lost.  Dataset import batches are kept while their dataset exists so
        that dataset removal can still rebuild statistics.
        """
        if days <= 0:
            return 0
        now = int(time.time() if now is None else now)
        cutoff = now - days * 86400
        with self.transaction():
            cur = self.con.execute("DELETE FROM events WHERE source='typing' AND ts < ?", (cutoff,))
        return cur.rowcount

    def checkpoint(self) -> None:
        try:
            self.con.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except Exception:
            pass
