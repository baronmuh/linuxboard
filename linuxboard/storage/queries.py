from __future__ import annotations

from .common import *  # noqa: F401,F403


class QueryMixin:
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
        self.blocked_set(lang)
        s = self._manual_cache.get(lang)
        if s is None:
            s = {r["word"] for r in self.con.execute("SELECT word FROM manual_words WHERE lang=?", (lang,))}
            self._manual_cache[lang] = s
        return set(s)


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
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used FROM words WHERE lang=? "
            "AND (import_count+learn_count)>0 ORDER BY (import_count+learn_count) DESC LIMIT ?",
            (lang, int(limit))).fetchall()
        return [(r["word"], float(int(r["import_count"]) + int(r["learn_count"]))) for r in rows]


    def unigram_total(self, lang: str) -> tuple[int, int]:
        revision = (self.con.total_changes, self.data_version())
        if revision != self._unigram_totals_revision:
            self._unigram_totals_cache.clear()
            self._unigram_totals_revision = revision
        cached = self._unigram_totals_cache.get(lang)
        if cached is not None and not self._in_tx:
            return cached
        row = self.con.execute(
            "SELECT COALESCE(SUM(import_count),0) AS imp, COALESCE(SUM(learn_count),0) AS lrn "
            "FROM words WHERE lang=?", (lang,)).fetchone()
        totals = (int(row["imp"]), int(row["lrn"])) if row else (0, 0)
        if not self._in_tx:
            self._unigram_totals_cache[lang] = totals
        return totals


    def prefix_words(self, lang: str, prefix: str, limit: int = 4000) -> list[tuple[str, int, int, int]]:
        hi = prefix + "\U0010ffff"
        rows = self.con.execute(
            "SELECT word, import_count, learn_count, last_used FROM words "
            "WHERE lang=? AND word>=? AND word<? ORDER BY (import_count+learn_count) DESC, word LIMIT ?",
            (lang, prefix, hi, limit)).fetchall()
        out = [(r["word"], int(r["import_count"]), int(r["learn_count"]), int(r["last_used"])) for r in rows]
        seen = {r[0] for r in out}
        for w in self.manual_set(lang):
            if w.startswith(prefix) and w not in seen:
                out.append((w, 0, 0, 0))
        return out


    def words_counts_batch(self, lang: str, words: Iterable[str]) -> dict[str, tuple[int, int, int]]:
        words = list(words)
        out: dict[str, tuple[int, int, int]] = {}
        for i in range(0, len(words), 400):
            chunk = words[i:i + 400]
            q = ",".join("?" * len(chunk))
            for r in self.con.execute(
                    f"SELECT word, import_count, learn_count, last_used FROM words WHERE lang=? AND word IN ({q})",
                    (lang, *chunk)):
                out[r["word"]] = (int(r["import_count"]), int(r["learn_count"]), int(r["last_used"]))
        return out


    def _correction_candidate_statistics(self, lang: str, typed_word: str, candidate_words: Iterable[str]) -> dict[str, tuple]:
        candidates = list(candidate_words)
        result = {}
        for offset in range(0, len(candidates), 400):
            batch = candidates[offset:offset + 400]
            placeholders = ",".join("(?)" for _ in batch)
            rows = self.con.execute(
                f"WITH candidates(word) AS (VALUES {placeholders}) "
                "SELECT candidates.word, COALESCE(w.import_count,0), COALESCE(w.learn_count,0), "
                "COALESCE(w.last_used,0), COALESCE(c.accepted,0), COALESCE(c.rejected,0), COALESCE(r.count,0) "
                "FROM candidates LEFT JOIN words w ON w.lang=? AND w.word=candidates.word "
                "LEFT JOIN corrections c ON c.lang=? AND c.wrong=? AND c.right=candidates.word "
                "LEFT JOIN correction_rejections r ON r.lang=? AND r.wrong=? AND r.right=candidates.word",
                (*batch, lang, lang, typed_word, lang, typed_word))
            for row in rows:
                result[row[0]] = tuple(int(value) for value in row[1:])
        return result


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
        r = self.con.execute(
            "SELECT COALESCE(SUM(import_count),0) AS imp, COALESCE(SUM(learn_count),0) AS lrn "
            "FROM ngrams WHERE lang=? AND ord=? AND ctx=?", (lang, ord_, ctx)).fetchone()
        if not r:
            return 0, 0
        return int(r["imp"]), int(r["lrn"])


    def next_word_distribution(self, lang: str, ord_: int, ctx: str, limit: int = 48):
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


    def deliberate_rejection_for_wrong(self, langs: Iterable[str], wrong: str) -> bool:
        langs = [str(l) for l in langs if l]
        if not langs:
            return False
        q = ",".join("?" * len(langs))
        row = self.con.execute(
            f"SELECT 1 FROM correction_rejections WHERE wrong=? AND lang IN ({q}) LIMIT 1",
            (wrong, *langs)).fetchone()
        return bool(row)


    def deliberate_correction_rejections_batch(self, lang: str, wrong: str,
                                                rights: Iterable[str]) -> dict[str, int]:
        rights = list(rights)
        out: dict[str, int] = {}
        for i in range(0, len(rights), 400):
            chunk = rights[i:i + 400]
            q = ",".join("?" * len(chunk))
            for r in self.con.execute(
                    f"SELECT right, count FROM correction_rejections WHERE lang=? AND wrong=? AND right IN ({q})",
                    (lang, wrong, *chunk)):
                out[r["right"]] = int(r["count"])
        return out


    def style_counts(self, lang: str) -> dict[str, int]:
        return {r["key"]: int(r["value"]) for r in self.con.execute("SELECT key, value FROM style WHERE lang=?", (lang,))}


    def manual_words(self, lang: str) -> list[str]:
        return sorted(self.manual_set(lang))

