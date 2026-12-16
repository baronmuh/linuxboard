"""Read-only base language models (bundled dictionaries + n-grams)."""
from __future__ import annotations

import bisect
import sqlite3
import threading
from pathlib import Path

from . import paths
from .tokenizer import deaccent_key


class BaseModel:
    def __init__(self, lang: str, path: str | Path | None = None):
        self.lang = lang
        self.path = Path(path) if path else paths.base_model_path(lang)
        if not self.path.exists():
            raise FileNotFoundError(f"base model for {lang} not found at {self.path}")
        self.con = sqlite3.connect(f"file:{self.path}?mode=ro&immutable=1", uri=True, check_same_thread=False)
        self.con.execute("PRAGMA query_only=ON")
        self.words: dict[str, tuple[float, float, int]] = {}
        self._sorted: list[str] | None = None
        self._ranks: list[float] | None = None
        self._deaccent: dict[str, list[tuple[str, float]]] | None = None
        self._apostrophe: dict[str, list[tuple[str, float, int]]] | None = None
        self._lock = threading.Lock()
        for word, freq, caps, corpus in self.con.execute("SELECT word, freq, caps, corpus FROM words"):
            self.words[word] = (float(freq), float(caps), int(corpus))

    # ----------------------------------------------------------- dictionary
    def word_info(self, word: str):
        return self.words.get(word)

    def is_word(self, word: str) -> bool:
        return word in self.words

    def canonical_case(self, word: str) -> bool:
        """True when the base corpus consistently capitalises this word (I, Paris…)."""
        info = self.words.get(word)
        if not info:
            return False
        freq, caps, corpus = info
        return corpus >= 6 and caps >= 4 and (caps / max(1, corpus)) >= 0.9

    def prepare(self):
        """Build lookup indexes up front so the first keystroke is not delayed."""
        if self._sorted is None:
            self._build_sorted()
        if self.lang == "en" and self._apostrophe is None:
            self._build_apostrophe()
        if self.lang == "fr" and self._deaccent is None:
            self._build_deaccent()

    def _build_sorted(self):
        items = sorted(self.words.items())
        self._sorted = [w for w, _info in items]
        self._ranks = [info[0] for _w, info in items]

    def prefix(self, prefix: str, limit: int = 40) -> list[tuple[str, float]]:
        if not prefix:
            return []
        if self._sorted is None:
            self._build_sorted()
        lo = bisect.bisect_left(self._sorted, prefix)
        hi = bisect.bisect_left(self._sorted, prefix + "\uffff")
        out = [(self._sorted[i], self._ranks[i]) for i in range(lo, hi)]
        out.sort(key=lambda x: x[1], reverse=True)
        return out[:limit]

    def _build_deaccent(self):
        d: dict[str, list[tuple[str, float]]] = {}
        for w, (freq, caps, corpus) in self.words.items():
            k = deaccent_key(w)
            if k != w:
                d.setdefault(k, []).append((w, freq))
        for k in d:
            d[k].sort(key=lambda x: x[1], reverse=True)
        self._deaccent = d

    def _build_apostrophe(self):
        d: dict[str, list[tuple[str, float, int]]] = {}
        for w, (freq, caps, corpus) in self.words.items():
            if "'" in w:
                k = w.replace("'", "")
                d.setdefault(k, []).append((w, freq, corpus))
        for k in d:
            d[k].sort(key=lambda x: x[1], reverse=True)
        self._apostrophe = d

    def apostrophe_variants(self, bare: str, limit: int = 8) -> list[tuple[str, float, int]]:
        """Dictionary words that become ``bare`` when apostrophes are removed
        (dont -> don't, im -> i'm, aujourdhui -> aujourd'hui)."""
        if getattr(self, "_apostrophe", None) is None:
            self._build_apostrophe()
        return self._apostrophe.get(bare, [])[:limit]

    def deaccent_variants(self, key: str, limit: int = 20) -> list[tuple[str, float]]:
        if self._deaccent is None:
            self._build_deaccent()
        return self._deaccent.get(key, [])[:limit]

    # -------------------------------------------------------------- n-grams
    def ngram_counts(self, ord_: int, ctx: str, limit: int = 40) -> list[tuple[str, float]]:
        rows = self.con.execute(
            "SELECT word, count FROM ngrams WHERE ord=? AND ctx=? ORDER BY count DESC LIMIT ?",
            (ord_, ctx, limit)).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def ngram_total(self, ord_: int, ctx: str) -> float:
        r = self.con.execute("SELECT COALESCE(SUM(count),0) FROM ngrams WHERE ord=? AND ctx=?", (ord_, ctx)).fetchone()
        return float(r[0]) if r else 0.0

    def stats(self) -> dict:
        row = self.con.execute("SELECT COUNT(*) FROM ngrams").fetchone()
        return {"words": len(self.words), "ngrams": int(row[0]) if row else 0, "lang": self.lang}

    def close(self):
        con = getattr(self, "con", None)
        if con is None:
            return
        try:
            con.close()
        except Exception:
            pass
        self.con = None

    def __del__(self):
        self.close()
