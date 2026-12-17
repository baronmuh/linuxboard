from __future__ import annotations

from .common import *  # noqa: F401,F403


class LanguageMixin:
    def _case_probability(self, lang: str, word: str, settings: dict | None = None) -> tuple[float, float]:
        w = word.lower()
        key = (lang, w, self._cache_version)
        cached = self._case_cache.get(key)
        if cached is not None:
            return cached
        caps, corpus = self.base(lang).case_stats(w)
        pcaps, pcorpus = self.store.word_case_stats(lang, w)
        total_caps = caps + pcaps
        total_corpus = corpus + pcorpus
        val = ((total_caps + 0.5) / (total_corpus + 1.0), total_corpus) if total_corpus > 0 else (0.0, 0.0)
        self._case_cache[key] = val
        if len(self._case_cache) > 16000:
            self._case_cache.clear()
        return val


    def _prefetch_case(self, lang: str, words) -> None:
        missing = []
        seen = set()
        for w in words:
            lw = w.lower()
            if lw in seen:
                continue
            seen.add(lw)
            if (lang, lw, self._cache_version) not in self._case_cache:
                missing.append(lw)
        if not missing:
            return
        batch = self.store.words_case_batch(lang, missing)
        base = self.base(lang)
        for w in missing:
            caps, corpus = base.case_stats(w)
            pcaps, pcorpus = batch.get(w, (0, 0))
            tc = caps + pcaps
            tn = corpus + pcorpus
            val = ((tc + 0.5) / (tn + 1.0), tn) if tn > 0 else (0.0, 0.0)
            self._case_cache[(lang, w, self._cache_version)] = val


    def canonical(self, word: str, lang: str) -> bool:
        p, corpus = self._case_probability(lang, word)
        return corpus >= 6.0 and p >= 0.90


    def display_word(self, word: str, lang: str, sentence_start: bool = False,
                     typed: str | None = None) -> str:
        if not word:
            return word
        if typed and len(typed) > 1 and typed.isupper() and typed.isalpha():
            return word.upper()
        caps = sentence_start or (typed is not None and typed[:1].isupper()) or self.canonical(word, lang)
        if not caps:
            return word
        return word[:1].upper() + word[1:]


    @staticmethod
    def has_accent(word: str) -> bool:
        return strip_accents(word) != word


    def _lang_votes(self, context_words: list[str], langs: list[str]) -> dict[str, float]:
        votes: dict[str, float] = defaultdict(float)
        for i, w in enumerate(reversed(context_words[-4:])):
            weight = 1.0 / (i + 1)
            for lang in langs:
                try:
                    info = self.base(lang).word_info(w)
                except Exception:
                    info = None
                if info:
                    freq, caps, corpus = info
                    votes[lang] += weight * ((1.0 + min(1.0, math.log1p(corpus) / 10.0)) if corpus > 0 else 0.03)
                imp, learn = self.store.word_counts(lang, w)
                if imp + learn > 0:
                    votes[lang] += weight * (0.4 + 0.2 * min(1.0, math.log1p(imp + learn) / 4.0))
        return votes


    def context_lang(self, context_words: list[str], langs: list[str], primary: str = "en") -> str:
        if len(langs) == 1:
            return langs[0]
        votes = self._lang_votes(context_words, langs)
        if votes:
            best = max(votes, key=votes.get)
            if votes[best] >= 0.5:
                return best
        return primary if primary in langs else langs[0]


    def guess_lang(self, word: str, context_words: list[str], langs: list[str], primary: str = "en") -> str:
        if len(langs) == 1:
            return langs[0]
        w = word.lower()
        scores: dict[str, float] = {}
        for lang in langs:
            info = self.base(lang).word_info(w)
            score = 0.0
            if info:
                corpus = info[2]
                score += 1.0 + (min(5.0, math.log1p(info[0]) / 2.0) if corpus > 0 else 0.1)
            imp, learn = self.store.word_counts(lang, w)
            if imp + learn > 0:
                score += 0.55 + 0.45 * min(1.0, math.log1p(imp + learn) / 4.0)
            scores[lang] = score
        best = max(scores, key=scores.get)
        second = max((v for k, v in scores.items() if k != best), default=0.0)
        if scores[best] > 0 and scores[best] >= second + 0.25:
            return best
        return self.context_lang(context_words, langs, primary)

