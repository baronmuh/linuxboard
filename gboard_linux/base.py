"""Read-only base language models (bundled dictionaries + n-grams)."""
from __future__ import annotations

import bisect
import math
import sqlite3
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
        self.total_freq = 0.0
        self._sorted: list[str] | None = None
        self._ranks: list[float] | None = None
        self._deaccent: dict[str, list[tuple[str, float]]] | None = None
        self._apostrophe: dict[str, list[tuple[str, float, int]]] | None = None
        self._alphabet: str | None = None
        self._top_words: list[str] | None = None
        self._char: dict[int, dict[str, float]] | None = None
        self._char_prefix: dict[int, dict[str, float]] | None = None
        self._char_total: dict[int, float] = {}
        for word, freq, caps, corpus in self.con.execute("SELECT word, freq, caps, corpus FROM words"):
            self.words[word] = (float(freq), float(caps), int(corpus))
            self.total_freq += float(freq)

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
        self.alphabet()
        self._load_char_model()

    def alphabet(self) -> str:
        """Character inventory learned from the lexicon (no hardcoded alphabets)."""
        if self._alphabet is None:
            chars = []
            try:
                chars = [r[0] for r in self.con.execute(
                    "SELECT ch FROM alphabet ORDER BY weight DESC, ch ASC") if r and r[0]]
            except Exception:
                chars = []
            if not chars:
                seen = set()
                for w in self.words:
                    for ch in w:
                        if ch.isalpha():
                            seen.add(ch)
                chars = sorted(seen)
            self._alphabet = "".join(chars)
        return self._alphabet

    def alias_variants(self, kind: int, key: str, limit: int = 24) -> list[tuple[str, float, float, int]]:
        """Lexicon words reachable by a generic folded (0) or compact (1) key."""
        try:
            rows = self.con.execute(
                "SELECT a.word, w.freq, w.caps, w.corpus FROM aliases a JOIN words w ON w.word=a.word "
                "WHERE a.kind=? AND a.key=? ORDER BY w.freq DESC LIMIT ?", (int(kind), key, int(limit))).fetchall()
        except Exception:
            return []
        return [(r[0], float(r[1]), float(r[2]), int(r[3])) for r in rows]

    def top_words(self, limit: int = 80) -> list[str]:
        if self._top_words is None:
            try:
                rows = self.con.execute(
                    "SELECT word FROM words ORDER BY freq DESC LIMIT 400").fetchall()
                self._top_words = [r[0] for r in rows]
            except Exception:
                self._top_words = []
        return self._top_words[:int(limit)]

    def _load_char_model(self):
        if self._char is not None:
            return
        self._char = {1: {}, 2: {}, 3: {}}
        self._char_prefix = {2: {}, 3: {}}
        try:
            rows = self.con.execute("SELECT n, ngram, count FROM char_ngrams").fetchall()
        except Exception:
            rows = []
        for n, gram, count in rows:
            n = int(n)
            if n not in self._char:
                continue
            c = float(count)
            self._char[n][gram] = c
            self._char_total[n] = self._char_total.get(n, 0.0) + c
            if n >= 2:
                pref = gram[:-1]
                self._char_prefix[n][pref] = self._char_prefix[n].get(pref, 0.0) + c

    def spelling_logprob(self, word: str) -> float:
        """Average character log-probability under a smoothed trigram model
        trained on the lexicon.  Used to rank spelling candidates of any
        language by learned orthographic plausibility."""
        self._load_char_model()
        if not self._char or not self._char.get(1):
            return 0.0
        v = max(1, len(self._char[1]))
        a = 0.5
        lp = 0.0
        n = 0
        padded = "^^" + word.lower() + "$$"
        for i, ch in enumerate(padded):
            c1 = self._char[1].get(ch, 0.0)
            p1 = (c1 + 0.1) / (self._char_total.get(1, 0.0) + 0.1 * v)
            if i == 0:
                p = p1
            else:
                prev = padded[i - 1]
                c2 = self._char[2].get(prev + ch, 0.0)
                den2 = self._char_prefix[2].get(prev, 0.0)
                p2 = (c2 + a * p1) / (den2 + a)
                if i >= 2:
                    pref = padded[i - 2:i]
                    c3 = self._char[3].get(pref + ch, 0.0)
                    den3 = self._char_prefix[3].get(pref, 0.0)
                    p = (c3 + a * p2) / (den3 + a)
                else:
                    p = p2
            lp += math.log(max(p, 1e-12))
            n += 1
        return lp / max(1, n)

    def case_stats(self, word: str) -> tuple[float, float]:
        info = self.words.get(word)
        if not info:
            return 0.0, 0.0
        return float(info[1]), float(info[2])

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

    def ngram_context(self, ord_: int, ctx: str, limit: int = 48):
        """Return ([(word, count)...], total) for a context in one query."""
        rows = self.con.execute(
            "SELECT word, count, SUM(count) OVER () AS total FROM ngrams "
            "WHERE ord=? AND ctx=? ORDER BY count DESC LIMIT ?",
            (ord_, ctx, int(limit))).fetchall()
        if not rows:
            return [], 0.0
        total = float(rows[0][2]) if rows[0][2] is not None else 0.0
        return [(r[0], float(r[1])) for r in rows], total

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
