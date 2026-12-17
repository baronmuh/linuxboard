"""Statistically learned prediction and correction engine.

All linguistic decisions are derived from data: the bundled base model learns
word frequencies, n-gram probabilities, casing statistics, a character n-gram
spelling model and generic folded/compact lexical aliases; the personal model
learns the same kinds of statistics from imports and everyday typing and adds
reversible accepted/rejected correction preferences.

No word-specific corrections, language-specific accent exceptions or
capitalisation rules are encoded here.  Accent restoration, contraction
restoration, spelling correction and learned casing all follow from generic
candidate generation (learned alphabet edits + folded/compact aliases) ranked
by a smoothed mixture language model with a no-change hypothesis.
"""
from __future__ import annotations

import math
import time
import unicodedata
from collections import defaultdict
from typing import Any

from .base import BaseModel, EmptyBaseModel
from .store import PersonalStore
from .tokenizer import (compact_key, fold_key, strip_accents, graphemes,
                        is_letter, is_mark, CONNECTORS)

# Statistical smoothing / decoding hyper-parameters (generic, language-neutral).
ORDER_PRIOR = 1.0
IMPORT_PRIOR = 1.0
ORDER_SMOOTH_K = 4.0
UNIGRAM_PRIOR = 1500.0
RECENCY_BOOST = 0.5
ASSOC_WEIGHT = 0.1
EDIT_WEIGHT = 0.9
CHAR_WEIGHT = 0.45
CONTEXT_WEIGHT = 0.6
VARIANT_COST = 0.15
VALID_VARIANT_COST = 0.85
OOV_KEEP_SCORE = 0.15
OOV_KEEP_SCORE_NO_BASE = 0.55
CAP_MIN_PROB = 0.80
CAP_MIN_EVIDENCE = 4.0


def _now() -> float:
    return time.time()


class PredictionEngine:
    def __init__(self, store: PersonalStore, base_dir=None):
        self.store = store
        self.base_dir = base_dir
        self.bases: dict[str, BaseModel] = {}
        self._completion_cache: dict[tuple, Any] = {}
        self._next_cache: dict[tuple, Any] = {}
        self._correction_cache: dict[tuple, Any] = {}
        self._ctx_cache: dict[tuple, Any] = {}
        self._uni_cache: dict[tuple, float] = {}
        self._top_uni_cache: dict[tuple, Any] = {}
        self._counts_cache: dict[tuple, tuple[int, int, int]] = {}
        self._uni_total_cache: dict[tuple, tuple[int, int]] = {}
        self._boost_cache: dict[tuple, float] = {}
        self._case_cache: dict[tuple, tuple[float, float]] = {}
        self._unigram_models: dict[tuple, tuple] = {}
        self._context_models: dict[tuple, tuple] = {}
        self._alphabet_cache: dict[tuple, str] = {}
        self._personal_spell: dict[str, tuple[Any, Any, Any, Any]] = {}
        self._data_version = -1
        self._sig = None
        self._last_settings: dict | None = None
        # Stable generation number used in cache keys. External writers bump
        # PRAGMA data_version for every batch; coalesce those invalidations.
        self._cache_version = 0
        self._pending_external = False
        self._last_external_check = 0.0
        self._last_external_apply = 0.0
        self._external_grace_s = 2.0

    # ------------------------------------------------------------- lifecycle
    def base(self, lang: str) -> BaseModel | EmptyBaseModel:
        b = self.bases.get(lang)
        if b is None:
            path = self.base_dir / f"base_{lang}.db" if self.base_dir else None
            try:
                if path is not None:
                    b = BaseModel(lang, path)
                else:
                    b = BaseModel(lang)
            except FileNotFoundError:
                # User-created languages have no bundled dictionary: all
                # vocabulary and context statistics come from imports/typing.
                b = EmptyBaseModel(lang)
            self.bases[lang] = b
        return b

    def is_continuous(self, lang: str) -> bool:
        try:
            return bool(self.store.is_continuous(lang))
        except Exception:
            return False

    def language_mode(self, lang: str) -> str:
        return "continuous" if self.is_continuous(lang) else "word"

    def close(self) -> None:
        self._completion_cache.clear()
        self._next_cache.clear()
        self._correction_cache.clear()
        self._ctx_cache.clear()
        self._uni_cache.clear()
        self._top_uni_cache.clear()
        self._counts_cache.clear()
        self._uni_total_cache.clear()
        self._boost_cache.clear()
        self._case_cache.clear()
        self._unigram_models.clear()
        self._context_models.clear()
        self._alphabet_cache.clear()
        self._personal_spell.clear()
        for base in self.bases.values():
            try:
                base.close()
            except Exception:
                pass
        self.bases.clear()

    def invalidate(self) -> None:
        self._completion_cache.clear()
        self._next_cache.clear()
        self._correction_cache.clear()
        self._ctx_cache.clear()
        self._uni_cache.clear()
        self._top_uni_cache.clear()
        self._counts_cache.clear()
        self._uni_total_cache.clear()
        self._boost_cache.clear()
        self._case_cache.clear()
        self._unigram_models.clear()
        self._context_models.clear()
        self._alphabet_cache.clear()
        self._cache_version += 1

    def sync(self, settings: dict) -> None:
        """Drop caches when settings changed or another process wrote the DB."""
        sig = self._settings_signature(settings)
        if sig != self._sig:
            self.invalidate()
            self._sig = sig
        now = time.monotonic()
        if now - self._last_external_check >= 0.2:
            self._last_external_check = now
            try:
                dv = self.store.data_version()
            except Exception:
                dv = self._data_version
            if dv != self._data_version:
                self._data_version = dv
                self._pending_external = True
        if self._pending_external and now - self._last_external_apply >= self._external_grace_s:
            self._pending_external = False
            self._last_external_apply = now
            self.invalidate()
        self._last_settings = settings

    @staticmethod
    def _settings_signature(s: dict) -> tuple:
        a = s.get("advanced", {})
        l = s.get("learning", {})
        p = s.get("panel", {})
        return (
            s.get("autocorrect"), s.get("typo_correction"), s.get("accent_correction"),
            s.get("autocomplete"), s.get("inline_completion"), s.get("accept_completion_on_space"),
            s.get("next_word_predictions"), s.get("auto_capitalize"),
            tuple(s.get("languages", ["en"])), s.get("primary_language"),
            s.get("max_suggestions"), s.get("autocorrect_threshold"),
            a.get("base_weight"), a.get("personal_boost"),
            a.get("recency_half_life_days"), a.get("min_word_length_completion"),
            a.get("max_candidates"),
            l.get("import_weight"), p.get("min_confidence"),
        )

    # --------------------------------------------------------------- weights
    def _base_weight(self, settings: dict) -> float:
        return float(settings.get("advanced", {}).get("base_weight", 1.0))

    def _import_weight(self, settings: dict) -> float:
        return float(settings.get("learning", {}).get("import_weight", 1.0))

    def _personal_boost(self, settings: dict) -> float:
        return float(settings.get("advanced", {}).get("personal_boost", 2.0))

    def _personal_score(self, imp: int, learn: int, last_used: int, settings: dict,
                        now: float | None = None) -> float:
        iw = self._import_weight(settings)
        pb = self._personal_boost(settings)
        score = float(imp) * iw + float(learn) * pb
        if learn > 0 and last_used:
            now = _now() if now is None else now
            half = max(0.5, float(settings.get("advanced", {}).get("recency_half_life_days", 14.0)))
            age_days = max(0.0, (now - last_used) / 86400.0)
            score *= 1.0 + RECENCY_BOOST * math.exp(-age_days / half)
        return score

    @staticmethod
    def _recency(last_used: int, settings: dict, now: float) -> float:
        if not last_used:
            return 1.0
        half = max(0.5, float(settings.get("advanced", {}).get("recency_half_life_days", 14.0)))
        age_days = max(0.0, (now - last_used) / 86400.0)
        return 1.0 + RECENCY_BOOST * math.exp(-age_days / half)

    def _case_probability(self, lang: str, word: str, settings: dict | None = None) -> tuple[float, float]:
        """Posterior probability that ``word`` is written capitalised, learned
        from base corpus statistics and personal/imported observations."""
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

    # ------------------------------------------------------- language scoring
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
                # Personal/imported lexicon evidence must be able to identify
                # a language on its own when no bundled dictionary exists.
                score += 0.55 + 0.45 * min(1.0, math.log1p(imp + learn) / 4.0)
            scores[lang] = score
        best = max(scores, key=scores.get)
        second = max((v for k, v in scores.items() if k != best), default=0.0)
        if scores[best] > 0 and scores[best] >= second + 0.25:
            return best
        return self.context_lang(context_words, langs, primary)

    # -------------------------------------------------------------- unigrams
    def _personal_counts(self, lang: str, word: str) -> tuple[int, int, int]:
        key = (lang, word, self._cache_version)
        cached = self._counts_cache.get(key)
        if cached is not None:
            return cached
        row = self.store.word_row(lang, word)
        val = (int(row["import_count"]), int(row["learn_count"]), int(row["last_used"])) if row else (0, 0, 0)
        self._counts_cache[key] = val
        if len(self._counts_cache) > 16000:
            self._counts_cache.clear()
        return val

    def _prefetch_counts(self, lang: str, words) -> None:
        missing = []
        seen = set()
        for w in words:
            if w in seen:
                continue
            seen.add(w)
            if (lang, w, self._cache_version) not in self._counts_cache:
                missing.append(w)
        if not missing:
            return
        batch = self.store.words_counts_batch(lang, missing)
        for w in missing:
            imp, learn, last = batch.get(w, (0, 0, 0))
            self._counts_cache[(lang, w, self._cache_version)] = (int(imp), int(learn), int(last))

    def _unigram_total(self, lang: str) -> tuple[int, int]:
        key = (lang, self._cache_version)
        cached = self._uni_total_cache.get(key)
        if cached is None:
            cached = self.store.unigram_total(lang)
            self._uni_total_cache[key] = cached
        return cached

    def _unigram_model(self, lang: str, settings: dict):
        key = (lang, self._cache_version)
        cached = self._unigram_models.get(key)
        if cached is not None:
            return cached
        base = self.bases.get(lang) or self.base(lang)
        imp_total, learn_total = self._unigram_total(lang)
        bw = self._base_weight(settings)
        iw = self._import_weight(settings)
        pb = self._personal_boost(settings)
        bt = base.total_freq
        inv_total = 1.0 / (bt * bw + imp_total * iw + learn_total * pb) if (bt * bw + imp_total * iw + learn_total * pb) > 0 else 0.0
        model = (inv_total, bw, iw, pb)
        self._unigram_models[key] = model
        return model

    def _unigram_prob(self, lang: str, word: str, settings: dict) -> float:
        w = word.lower()
        key = (lang, w, self._cache_version)
        cached = self._uni_cache.get(key)
        if cached is not None:
            return cached
        base = self.bases.get(lang) or self.base(lang)
        info = base.word_info(w)
        imp, learn, _last = self._personal_counts(lang, w)
        inv_total, bw, iw, pb = self._unigram_model(lang, settings)
        mass = (bw * info[0] if info else 0.0) + imp * iw + learn * pb
        prob = max(mass * inv_total, 1e-12)
        self._uni_cache[key] = prob
        if len(self._uni_cache) > 4000:
            self._uni_cache.clear()
        return prob

    def _top_unigram(self, lang: str, settings: dict, limit: int = 80) -> list[tuple[str, float]]:
        key = (lang, self._sig, self._cache_version, limit)
        cached = self._top_uni_cache.get(key)
        if cached is not None:
            return cached
        base = self.base(lang)
        words = set(base.top_words(100))
        words.update(w for w, _c in self.store.top_words(lang, 80))
        blocked = self.store.blocked_set(lang)
        self._prefetch_counts(lang, words)
        probs = []
        for w in words:
            if w in blocked:
                continue
            probs.append((w, self._unigram_prob(lang, w, settings)))
        probs.sort(key=lambda x: x[1], reverse=True)
        out = probs[:limit]
        self._top_uni_cache[key] = out
        if len(self._top_uni_cache) > 200:
            self._top_uni_cache.clear()
        return out

    # ---------------------------------------------------- contextual LM core
    def _ctx_for_next(self, context: list[str], k: int) -> list[str]:
        if len(context) >= k:
            return context[-k:]
        return ["<s>"] * (k - len(context)) + context

    def _ctx_source_data(self, lang: str, ctx_list: list[str], ord_: int, settings: dict):
        """Return the pooled count distribution for an n-gram context.

        Base, imported and everyday-typed counts are combined as a Bayesian
        count mixture: each evidence source contributes its configured weight
        times its effective count mass.  Imported/typed counts are recency
        weighted.  This lets a rich corpus shift the distribution strongly
        while a single typed observation adapts gently instead of overriding
        the base model.  Returned value: (sources, weight_sum, total_eff,
        unique_eff) with one pooled source, in the shape used by the context
        model.
        """
        ctx = " ".join(ctx_list)
        key = (lang, ord_, ctx, self._cache_version)
        cached = self._ctx_cache.get(key)
        if cached is not None or key in self._ctx_cache:
            return cached
        now = _now()
        base = self.base(lang)
        limit = max(40, min(160, self._depth(settings)))
        bw = self._base_weight(settings)
        iw = self._import_weight(settings)
        pb = self._personal_boost(settings)
        combined: dict[str, float] = {}
        learn_sum_eff = learn_sum_raw = 0.0
        imp_counts: dict[str, float] = {}

        b_rows, b_total = base.ngram_context(ord_, ctx, limit)
        if b_total > 0 and b_rows:
            for w, c in b_rows:
                combined[w] = combined.get(w, 0.0) + c * bw

        rows, raw_imp_total, raw_learn_total = self.store.next_word_distribution(lang, ord_, ctx, limit)
        imp_sum_eff = imp_sum_raw = 0.0
        for w, imp, learn, last in rows:
            if imp or learn:
                r = self._recency(last, settings, now)
                if imp:
                    eff = imp * r
                    imp_sum_eff += eff
                    imp_sum_raw += imp
                    imp_counts[w] = eff
                if learn:
                    eff = learn * r
                    learn_sum_eff += eff
                    learn_sum_raw += learn
                    if pb:
                        combined[w] = combined.get(w, 0.0) + eff * pb
        imp_eff_total = imp_sum_eff + max(0.0, raw_imp_total - imp_sum_raw)
        learn_eff_total = learn_sum_eff + max(0.0, raw_learn_total - learn_sum_raw)
        pool_total = b_total * bw + learn_eff_total * pb
        sat_pool = pool_total / (pool_total + ORDER_PRIOR) if pool_total > 0 else 0.0
        total_eff = sat_pool * pool_total
        sources: list[tuple[float, dict[str, float], float, float]] = []
        if pool_total > 0 and combined:
            sources.append((sat_pool, combined, pool_total, float(max(1, len(combined)))))
        if imp_eff_total > 0 and imp_counts and iw > 0:
            sat_imp = imp_eff_total / (imp_eff_total + IMPORT_PRIOR)
            sw_imp = iw * sat_imp
            sources.append((sw_imp, imp_counts, imp_eff_total, float(max(1, len(imp_counts)))))
            total_eff += sw_imp * imp_eff_total
        if not sources:
            self._ctx_cache[key] = None
            return None
        weight_sum = sum(s[0] for s in sources)
        unique_eff = sum(s[0] * s[3] for s in sources)
        res = (sources, weight_sum, total_eff, unique_eff)
        self._ctx_cache[key] = res
        if len(self._ctx_cache) > 600:
            self._ctx_cache.clear()
        return res

    def _context_model(self, lang: str, context: list[str], settings: dict):
        key = (lang, tuple(context[-4:]), self._cache_version)
        cached = self._context_models.get(key)
        if cached is not None:
            return cached
        parts = []
        for ord_ in (2, 3, 4):
            data = self._ctx_source_data(lang, self._ctx_for_next(context, ord_ - 1), ord_, settings)
            if not data:
                continue
            sources, weight_sum, total_eff, unique_eff = data
            if weight_sum <= 0:
                continue
            inv_ws = 1.0 / weight_sum
            prepared = tuple((sw, counts, 1.0 / total) for sw, counts, total, _uniq in sources)
            lam = total_eff / (total_eff + unique_eff + ORDER_SMOOTH_K) if total_eff > 0 else 0.0
            parts.append((prepared, inv_ws, lam))
        model = tuple(parts)
        self._context_models[key] = model
        if len(self._context_models) > 500:
            self._context_models.clear()
        return model

    def _next_prob_model(self, lang: str, word: str, model, settings: dict) -> float:
        w = word.lower()
        p = self._unigram_prob(lang, w, settings)
        for prepared, inv_ws, lam in model:
            raw = 0.0
            for sw, counts, inv_total in prepared:
                c = counts.get(w)
                if c:
                    raw += sw * c * inv_total
            raw *= inv_ws
            p = lam * raw + (1.0 - lam) * p
        return max(p, 1e-12)

    def _next_prob(self, lang: str, word: str, context: list[str], settings: dict) -> float:
        """Smoothed contextual probability P(word | context) with recursive
        Witten-Bell style interpolation across n-gram orders and unigram
        backoff, mixing base/import/personal sources."""
        return self._next_prob_model(lang, word, self._context_model(lang, context, settings), settings)

    def _context_boost(self, lang: str, word: str, context: list[str], settings: dict) -> float:
        """Pointwise mutual information between the word and its context under
        the learned language model (0 when there is no context)."""
        if not context:
            return 0.0
        key = (lang, word, tuple(context[-4:]), self._cache_version)
        cached = self._boost_cache.get(key)
        if cached is not None:
            return cached
        model = self._context_model(lang, context, settings)
        p_next = self._next_prob_model(lang, word, model, settings)
        p_uni = self._unigram_prob(lang, word, settings)
        val = math.log(max(p_next, 1e-12)) - math.log(max(p_uni, 1e-12))
        self._boost_cache[key] = val
        if len(self._boost_cache) > 20000:
            self._boost_cache.clear()
        return val

    # ------------------------------------------------------------ completion
    def _depth(self, settings: dict) -> int:
        try:
            return max(8, min(400, int(settings.get("advanced", {}).get("max_candidates", 48))))
        except (TypeError, ValueError):
            return 48

    def _prefix_key(self, langs, prefix, settings):
        return (tuple(langs), prefix, settings.get("max_suggestions", 5),
                settings.get("advanced", {}).get("base_weight"),
                settings.get("learning", {}).get("import_weight"),
                settings.get("advanced", {}).get("personal_boost"), self._depth(settings))

    def completions(self, buffer: str, langs: list[str], settings: dict, limit: int = 8,
                    sentence_start: bool = False, context: list[str] | None = None) -> list[dict]:
        prefix = buffer.lower()
        if not prefix or not all(is_letter(ch) or is_mark(ch) or ch in CONNECTORS for ch in prefix):
            return []
        self.sync(settings)
        context = [w.lower() for w in (context or [])][-4:]
        key = (self._prefix_key(langs, prefix, settings), buffer, sentence_start,
               tuple(context), self._cache_version)
        cached = self._completion_cache.get(key)
        if cached is not None:
            return [dict(c) for c in cached[:limit]]
        bw = self._base_weight(settings)
        depth = self._depth(settings)
        now = _now()
        blocked = set()
        for lang in langs:
            blocked |= self.store.blocked_set(lang)
        per_lang: list[dict] = []
        for lang in langs:
            base = self.base(lang)
            merged: dict[str, dict] = {}
            for w, freq in base.prefix(prefix, depth):
                merged[w] = {"word": w, "lang": lang, "score": freq * bw, "base": freq, "personal": 0.0}
            manual = self.store.manual_set(lang)
            pwords = self.store.prefix_words(lang, prefix, depth)
            # Base-only candidates have zero personal counts; populate the
            # count cache directly from the prefix query instead of issuing
            # another round of per-word queries for context ranking.
            for ent in merged.values():
                self._counts_cache[(lang, ent["word"], self._cache_version)] = (0, 0, 0)
            for w, imp, learn, last in pwords:
                self._counts_cache[(lang, w, self._cache_version)] = (int(imp), int(learn), int(last))
                ent = merged.get(w)
                if ent is None:
                    ent = {"word": w, "lang": lang, "score": 0.0, "base": 0.0, "personal": 0.0}
                    merged[w] = ent
                ps = self._personal_score(imp, learn, last, settings, now)
                if w in manual:
                    ps = max(ps, 1.0)
                ent["score"] += ps
                ent["personal"] += ps
            items = [ent for ent in merged.values() if ent["word"] != prefix
                     and len(ent["word"]) > len(prefix) and ent["word"] not in blocked]
            for ent in items:
                ent["rank_score"] = math.log1p(max(0.0, ent["score"]))
            if context:
                # Context PMI can only promote a candidate among the strongest
                # prefix matches; scoring a bounded top slice keeps typing fast.
                items.sort(key=lambda e: e["rank_score"], reverse=True)
                for ent in items[:16]:
                    boost = self._context_boost(lang, ent["word"], context, settings)
                    ent["rank_score"] += 0.5 * max(-8.0, min(8.0, boost))
            per_lang.extend(items)
        per_lang.sort(key=lambda c: c.get("rank_score", 0.0), reverse=True)
        typed_upper = buffer[:1].isupper()
        by_lang: dict[str, list[str]] = {}
        for ent in per_lang[:40]:
            by_lang.setdefault(ent["lang"], []).append(ent["word"])
        for l, ws in by_lang.items():
            self._prefetch_case(l, ws)
        out = []
        seen = set()
        for ent in per_lang:
            w = ent["word"]
            if w in seen:
                continue
            seen.add(w)
            out.append({
                "word": w, "lang": ent["lang"], "score": float(ent["score"]),
                "base": float(ent.get("base", 0.0)), "personal": float(ent.get("personal", 0.0)),
                "text": self.display_word(w, ent["lang"], sentence_start, buffer if typed_upper else None),
            })
        out = out[:40]
        self._completion_cache[key] = out
        if len(self._completion_cache) > 400:
            self._completion_cache.clear()
        return [dict(c) for c in out[:limit]]

    def typed_word_score(self, buffer: str, langs: list[str], settings: dict) -> float:
        """Frequency score of the exact typed word, used to avoid overriding
        valid complete words with speculative completions."""
        w = buffer.lower()
        bw = self._base_weight(settings)
        best = 0.0
        for lang in langs:
            info = self.base(lang).word_info(w)
            if info:
                best = max(best, info[0] * bw)
            imp, learn = self.store.word_counts(lang, w)
            if imp or learn:
                row = self.store.word_row(lang, w)
                best = max(best, self._personal_score(imp, learn, int(row["last_used"]) if row else 0, settings))
            if w in self.store.manual_set(lang):
                best = max(best, 1.0)
        return best

    def typed_is_real_word(self, buffer: str, langs: list[str]) -> bool:
        """True when the exact buffer is a genuine vocabulary word (attested in
        the base corpus, learned, imported or manually added)."""
        w = buffer.lower()
        for lang in langs:
            b = self.base(lang)
            info = b.word_info(w)
            if info and info[2] > 0:
                return True
            imp, learn = self.store.word_counts(lang, w)
            # With a base lexicon, a single personal occurrence may be a typo;
            # for import-only languages the personal corpus is the lexicon, so
            # one observed occurrence already attests the word.
            min_count = 2 if getattr(b, "total_freq", 0.0) > 0 else 1
            if imp + learn >= min_count:
                return True
            if w in self.store.manual_set(lang):
                return True
        return False

    # ----------------------------------------------------------- next words
    def next_words(self, context: list[str], langs: list[str], settings: dict,
                   sentence_start: bool = False, limit: int = 8,
                   primary: str = "en") -> list[dict]:
        if not settings.get("next_word_predictions", True):
            return []
        self.sync(settings)
        context = [w.lower() for w in context if w and w not in ("<s>", "</s>")][-4:]
        if not context:
            return []
        cap_start = bool(sentence_start and settings.get("auto_capitalize", False))
        ctx_key = (tuple(context), tuple(langs), cap_start, limit, primary, self._cache_version)
        cached = self._next_cache.get(ctx_key)
        if cached is not None:
            return [dict(c) for c in cached[:limit]]
        ctx_lang = self.context_lang(context, langs, primary)
        iw = self._import_weight(settings)
        pb = self._personal_boost(settings)
        blocked = set()
        for lang in langs:
            blocked |= self.store.blocked_set(lang)
        all_scores: dict[str, dict] = {}
        for lang in langs:
            cand_words: set[str] = set()
            for ord_ in (2, 3, 4):
                data = self._ctx_source_data(lang, self._ctx_for_next(context, ord_ - 1), ord_, settings)
                if not data:
                    continue
                for _sw, counts, _total, _uniq in data[0]:
                    cand_words.update(counts.keys())
            if not cand_words:
                cand_words.update(w for w, _p in self._top_unigram(lang, settings, 60))
            self._prefetch_counts(lang, cand_words)
            lang_weight = 1.0 if lang == ctx_lang else 0.35
            model = self._context_model(lang, context, settings)
            for w in cand_words:
                if not w or w in blocked or w.startswith("<") or w == "</s>":
                    continue
                p = self._next_prob_model(lang, w, model, settings)
                if p <= 1e-12:
                    continue
                score = p * lang_weight
                ent = all_scores.get(w)
                if ent is None or score > ent["score"]:
                    all_scores[w] = {"word": w, "lang": lang, "score": score}
            # Skip-gram association model (word two positions back): a learned
            # lower-order context statistic that generalizes to unseen exact
            # n-grams, especially from imported domain text.
            if len(context) >= 2 and (iw or pb):
                rows_a = self.store.associations_after(lang, context[-2], max(10, min(60, self._depth(settings))))
                scored_a = []
                tot_a = 0.0
                for r in rows_a:
                    wgt = int(r["import_count"]) * iw + int(r["learn_count"]) * pb
                    if wgt > 0:
                        scored_a.append((r["b"], float(wgt)))
                        tot_a += wgt
                if tot_a > 0:
                    for w, wgt in scored_a:
                        if not w or w in blocked or w.startswith("<") or w == "</s>":
                            continue
                        score = lang_weight * ASSOC_WEIGHT * wgt / tot_a
                        ent = all_scores.get(w)
                        if ent is None or score > ent["score"]:
                            all_scores[w] = {"word": w, "lang": lang, "score": score}
        for l in {e["lang"] for e in all_scores.values()}:
            self._prefetch_case(l, [w for w, e in all_scores.items() if e["lang"] == l][:30])
        out = []
        for w, ent in all_scores.items():
            out.append({
                "word": w, "lang": ent["lang"], "score": float(ent["score"]),
                "text": self.display_word(w, ent["lang"], cap_start),
                "kind": "prediction", "confidence": float(ent["score"]),
            })
        out.sort(key=lambda c: c["score"], reverse=True)
        out = out[:30]
        self._next_cache[ctx_key] = out
        if len(self._next_cache) > 300:
            self._next_cache.clear()
        return [dict(c) for c in out[:limit]]

    # ----------------------------------------------------------- corrections
    @staticmethod
    def _correction_word_like(word: str) -> bool:
        """Letters/marks plus internal connectors (generic for any script)."""
        return bool(word) and any(is_letter(ch) for ch in word) and all(
            is_letter(ch) or is_mark(ch) or ch in CONNECTORS for ch in word)

    def _alphabet(self, lang: str) -> str:
        """Character/grapheme inventory from the base lexicon and personal words."""
        key = (lang, self._cache_version)
        cached = self._alphabet_cache.get(key)
        if cached is not None:
            return cached
        seen: list[str] = []
        chars: set[str] = set()
        try:
            for g in graphemes(self.base(lang).alphabet()):
                if g and g not in chars:
                    seen.append(g); chars.add(g)
        except Exception:
            pass
        try:
            for g in self.store.vocabulary_chars(lang):
                if g and g not in chars:
                    seen.append(g); chars.add(g)
        except Exception:
            pass
        alpha = "".join(seen)
        self._alphabet_cache[key] = alpha
        return alpha

    def _personal_spell_model(self, lang: str):
        """Smoothed character 1-3-gram model built from learned vocabulary.

        Used when no bundled base model exists for a user-created language.
        Cached by the number of distinct learned words so frequent updates to
        existing word counts do not rebuild it on every keystroke.
        """
        try:
            row = self.store.con.execute(
                "SELECT COUNT(*) AS n FROM words WHERE lang=? AND (import_count+learn_count)>0",
                (lang,)).fetchone()
            count = int(row["n"]) if row else 0
        except Exception:
            count = 0
        cached = self._personal_spell.get(lang)
        if cached is not None and cached[0] == count:
            return cached[1]
        c1: dict[str, float] = defaultdict(float)
        c2: dict[str, float] = defaultdict(float)
        c3: dict[str, float] = defaultdict(float)
        p2: dict[str, float] = defaultdict(float)
        p3: dict[str, float] = defaultdict(float)
        tot = [0.0, 0.0, 0.0]
        try:
            rows = self.store.con.execute(
                "SELECT word, import_count+learn_count AS c FROM words WHERE lang=? "
                "AND (import_count+learn_count)>0 ORDER BY c DESC LIMIT 3000", (lang,)).fetchall()
        except Exception:
            rows = []
        for r in rows:
            w = r["word"]
            wgt = float(max(1, int(r["c"] or 1)))
            gs = graphemes(w)
            padded = ["^", "^"] + gs + ["$", "$"]
            for i, ch in enumerate(padded):
                c1[ch] += wgt
                if i >= 1:
                    g2 = padded[i - 1] + ch; c2[g2] += wgt; p2[padded[i - 1]] += wgt
                if i >= 2:
                    g3 = padded[i - 2] + padded[i - 1] + ch; c3[g3] += wgt; p3[padded[i - 2] + padded[i - 1]] += wgt
            tot[0] += wgt * len(padded); tot[1] += wgt * (len(padded) - 1); tot[2] += wgt * (len(padded) - 2)
        model = (c1, c2, c3, p2, p3, tuple(tot))
        self._personal_spell[lang] = (count, model)
        return model

    def _spell_logprob(self, lang: str, word: str) -> float:
        base = self.base(lang)
        if base.total_freq > 0:
            return base.spelling_logprob(word)
        c1, c2, c3, p2, p3, tot = self._personal_spell_model(lang)
        if not c1 or tot[0] <= 0:
            return 0.0
        v = max(1, len(c1))
        a = 0.5
        lp = 0.0
        n = 0
        gs = graphemes(word.lower())
        padded = ["^", "^"] + gs + ["$", "$"]
        for i, ch in enumerate(padded):
            p1 = (c1.get(ch, 0.0) + 0.1) / (tot[0] + 0.1 * v)
            if i == 0:
                p = p1
            else:
                prev = padded[i - 1]
                p2v = (c2.get(prev + ch, 0.0) + a * p1) / (p2.get(prev, 0.0) + a)
                if i >= 2:
                    pref = padded[i - 2] + padded[i - 1]
                    p = (c3.get(pref + ch, 0.0) + a * p2v) / (p3.get(pref, 0.0) + a)
                else:
                    p = p2v
            lp += math.log(max(p, 1e-12))
            n += 1
        return lp / max(1, n)

    def _edits1(self, word: str, lang: str) -> dict[str, float]:
        """Generate strings within one generic grapheme edit of ``word`` using
        the alphabet learned from base + personal vocabularies."""
        alpha = list(dict.fromkeys(graphemes(self._alphabet(lang))))
        units = graphemes(word)
        out: dict[str, float] = {}

        def add(cand: str, cost: float):
            if cand == word or len(cand) > 64:
                return
            prev = out.get(cand)
            if prev is None or cost < prev:
                out[cand] = cost

        n = len(units)
        for i in range(n):
            a, b = units[:i], units[i + 1:]
            add("".join(a + b), 0.85)  # deletion (typed an extra grapheme)
            if i + 1 < n and units[i] != units[i + 1]:
                swapped = units[:i] + [units[i + 1], units[i]] + units[i + 2:]
                add("".join(swapped), 0.7)  # transposition
            for c in alpha:
                if c == units[i]:
                    continue
                add("".join(a + [c] + b), 1.0)  # substitution
        for i in range(n + 1):
            a, b = units[:i], units[i:]
            for c in alpha:
                if i < n and c == units[i]:
                    continue
                add("".join(a + [c] + b), 0.9)  # insertion (missing grapheme)
        return out

    def _word_base_score(self, lang: str, word: str, settings: dict, now: float,
                         info=None, pers=None, manual=None) -> float:
        base = self.base(lang)
        info = info if info is not None else base.word_info(word)
        if pers is None:
            imp, learn, last = self._personal_counts(lang, word)
        else:
            imp, learn, last = pers
        if manual is None:
            manual = self.store.manual_set(lang)
        score = 0.0
        if info:
            score += info[0] * self._base_weight(settings)
        score += self._personal_score(imp, learn, last, settings, now)
        if word in manual:
            score = max(score, 1.0)
        return score

    def _collect_correction_candidates(self, typed: str, langs: list[str], settings: dict,
                                       context: list[str], ctx_lang: str, sentence_start: bool):
        """Return (pool, keep_best) where pool is {word: candidate-dict}."""
        ac_on = bool(settings.get("accent_correction", True))
        tc_on = bool(settings.get("typo_correction", True))
        pool: dict[str, dict] = {}
        keep_best = None
        now = _now()
        typed_fold = fold_key(typed)
        typed_compact = compact_key(typed)
        typed_spell = None

        for lang in langs:
            base = self.base(lang)
            manual = self.store.manual_set(lang)
            blocked = self.store.blocked_set(lang)
            imp_t, learn_t = self.store.word_counts(lang, typed)
            min_attested = 2 if getattr(base, "total_freq", 0.0) > 0 else 1
            exists = base.is_word(typed) or (imp_t + learn_t) >= min_attested or typed in manual

            if exists:
                freq_t = self._word_base_score(lang, typed, settings, now, manual=manual)
                if freq_t > 0 or typed in manual:
                    score_t = math.log1p(max(0.0, freq_t))
                    if context:
                        score_t += CONTEXT_WEIGHT * max(0.0, min(4.0, self._context_boost(lang, typed, context, settings)))
                    if keep_best is None or score_t > keep_best["score"]:
                        keep_best = {"word": typed, "lang": lang, "score": score_t, "freq": freq_t}

            cands: dict[str, dict] = {}

            def add_cand(w: str, cost: float, why: str, cap_prob: float | None = None):
                if w == typed and why != "capitalization":
                    return
                prev = cands.get(w)
                if prev is None or cost < prev["cost"]:
                    cands[w] = {"cost": float(cost), "why": why, "cap_prob": cap_prob}

            # Generic folded/compact lexicon aliases (any language).
            if ac_on or tc_on:
                variant_cost = VALID_VARIANT_COST if exists else VARIANT_COST
                seen_alias = set()
                if ac_on:
                    for w, _f, _caps, _corp in base.alias_variants(0, typed_fold, 16):
                        if w != typed:
                            add_cand(w, variant_cost, "accent")
                            seen_alias.add(w)
                if tc_on or ac_on:
                    for w, _f, _caps, _corp in base.alias_variants(1, typed_compact, 16):
                        if w == typed or w in seen_alias:
                            continue
                        if fold_key(w) == typed_fold:
                            if ac_on:
                                add_cand(w, variant_cost, "accent")
                        elif tc_on:
                            add_cand(w, variant_cost + 0.1, "contraction")

            # Generic single-edit spelling candidates.  Valid words are treated
            # as intentional choices; only unknown/misspelled forms generate
            # typo candidates (plus generic variants/casing above).
            if tc_on and not exists:
                for w, cost in self._edits1(typed, lang).items():
                    if w == typed:
                        continue
                    wf = fold_key(w)
                    if wf == typed_fold:
                        if ac_on:
                            add_cand(w, VARIANT_COST, "accent")
                        continue
                    if compact_key(w) == typed_compact and wf != typed_fold:
                        add_cand(w, VARIANT_COST + 0.1, "contraction")
                    else:
                        add_cand(w, cost, "typo")

            # Learned casing: any word with sufficient observed capitalisation
            # gets a case-restoration candidate; no word-specific rules.
            if typed == typed.lower() and self._correction_word_like(typed):
                cap_prob, cap_ev = self._case_probability(lang, typed, settings)
                if cap_ev >= CAP_MIN_EVIDENCE and cap_prob >= CAP_MIN_PROB:
                    add_cand(typed, 0.0, "capitalization", cap_prob=cap_prob)

            if not cands:
                continue
            allw = list(cands.keys())
            lookup_words = allw + ([typed] if typed not in cands else [])
            pers = self.store.words_counts_batch(lang, lookup_words)
            for w in lookup_words:
                imp, learn, last = pers.get(w, (0, 0, 0))
                self._counts_cache[(lang, w, self._cache_version)] = (int(imp), int(learn), int(last))
            biases = self.store.correction_bias_batch(lang, typed, allw)
            prelim: list[dict] = []
            for w, meta in cands.items():
                if w in blocked:
                    continue
                info = base.word_info(w)
                imp, learn, last = pers.get(w, (0, 0, 0))
                is_manual = w in manual
                if not info and not (imp or learn) and not is_manual:
                    continue
                freq = self._word_base_score(lang, w, settings, now, info=info,
                                             pers=(imp, learn, last), manual=manual)
                if freq <= 0 and meta["why"] != "capitalization":
                    continue
                if meta["why"] == "capitalization":
                    freq = max(freq, self._word_base_score(lang, typed, settings, now, manual=manual))
                acc, rej = biases.get(w, (0, 0))
                if rej >= 2 and acc == 0:
                    continue
                bias = 0.25 * min(acc, 8) - 0.22 * min(rej, 8)
                if typed_spell is None:
                    typed_spell = self._spell_logprob(lang, typed)
                spell_diff = self._spell_logprob(lang, w) - typed_spell if w != typed else 0.0
                base_score = (math.log1p(max(0.0, freq))
                              - EDIT_WEIGHT * meta["cost"]
                              + CHAR_WEIGHT * spell_diff
                              + bias)
                if meta["why"] == "capitalization":
                    p = min(max(float(meta.get("cap_prob", 0.9)), 1e-4), 1.0 - 1e-4)
                    base_score += math.log(p / (1.0 - p))
                prelim.append({"word": w, "lang": lang, "score": float(base_score),
                               "cost": float(meta["cost"]), "why": meta["why"],
                               "freq": float(freq), "bias": float(bias),
                               "accepted": acc, "rejected": rej, "base": bool(info)})
            # Context PMI is relatively expensive; refine only the strongest
            # candidates by prior/channel score.
            prelim.sort(key=lambda c: c["score"], reverse=True)
            for ent in prelim[:12]:
                if context:
                    # Context support only promotes; unfamiliar/domain context
                    # must not penalise an otherwise strong spelling correction.
                    boost = max(0.0, min(4.0, self._context_boost(lang, ent["word"], context, settings)))
                    ent["score"] += CONTEXT_WEIGHT * boost
                prev = pool.get(ent["word"])
                if prev is None or ent["score"] > prev["score"]:
                    pool[ent["word"]] = ent
        return pool, keep_best

    def corrections(self, buffer: str, context: list[str], langs: list[str], settings: dict,
                    limit: int = 5, sentence_start: bool = False, primary: str = "en") -> list[dict]:
        typed = buffer.lower()
        if not typed or not self._correction_word_like(typed):
            return []
        # Single-grapheme buffers are only considered when they are attested
        # vocabulary; otherwise one-keystroke input should never be "corrected".
        if len(graphemes(typed)) < 2 and not any(self.typed_is_real_word(typed, [l]) for l in langs):
            return []
        if not (settings.get("autocorrect", True) or settings.get("accent_correction", True)
                or settings.get("typo_correction", True)):
            return []
        self.sync(settings)
        key = ("corr", typed, tuple(context[-4:]), tuple(langs), sentence_start, self._cache_version)
        cached = self._correction_cache.get(key)
        if cached is not None:
            return [dict(c) for c in cached[:limit]]
        ctx_lang = self.context_lang(context, langs, primary)
        pool, keep_best = self._collect_correction_candidates(
            typed, langs, settings, context, ctx_lang, sentence_start)
        if not pool:
            self._correction_cache[key] = []
            return []
        scored = sorted(pool.values(), key=lambda c: c["score"], reverse=True)[:12]
        maxs = scored[0]["score"]
        masses = [math.exp(max(-30.0, c["score"] - maxs)) for c in scored]
        corr_mass = sum(masses)
        if keep_best is not None:
            keep_mass = math.exp(max(-30.0, keep_best["score"] - maxs))
        else:
            # Unseen/unknown input competes with an OOV floor derived from the
            # same log-evidence scale as the correction scores: plausible rare
            # lexicon words cannot trigger confident replacement.  Import-only
            # languages have a sparser vocabulary (and no base lexicon), so an
            # unseen word is more likely a genuine held-out word; raise the
            # floor accordingly to keep false corrections low.
            has_base = any(getattr(self.base(l), "total_freq", 0.0) > 0 for l in langs)
            oov_floor = OOV_KEEP_SCORE if has_base else OOV_KEEP_SCORE_NO_BASE
            keep_mass = math.exp(max(-30.0, oov_floor - maxs))
        denom = corr_mass + keep_mass
        by_lang: dict[str, list[str]] = {}
        for c in scored:
            by_lang.setdefault(c["lang"], []).append(c["word"])
        for l, ws in by_lang.items():
            self._prefetch_case(l, ws)
        out = []
        for c, mass in zip(scored, masses):
            conf = mass / denom if denom > 0 else 0.0
            out.append({
                "word": c["word"], "lang": c["lang"], "score": float(c["score"]),
                "confidence": float(conf), "why": c["why"], "cost": float(c["cost"]),
                "text": self.display_word(c["word"], c["lang"], sentence_start,
                                          buffer if buffer[:1].isupper() else None),
                "kind": "correction",
            })
        self._correction_cache[key] = out
        if len(self._correction_cache) > 300:
            self._correction_cache.clear()
        return [dict(c) for c in out[:limit]]

    # -------------------------------------------------------------- combined
    def suggest(self, buffer: str, context: list[str], sentence_start: bool, settings: dict,
                primary: str = "en") -> dict:
        """Return the full candidate set and the active automatic choices."""
        self.sync(settings)
        langs = list(settings.get("languages", ["en"])) or ["en"]
        maxs = int(settings.get("max_suggestions", 5))
        out: dict[str, Any] = {"candidates": [], "active_completion": None, "active_correction": None}
        cap_start = bool(sentence_start and settings.get("auto_capitalize", False))
        if not buffer:
            if not context:
                return out
            preds = self.next_words(context, langs, settings, sentence_start=sentence_start,
                                    limit=maxs, primary=primary)
            out["candidates"] = preds
            return out
        comps = []
        if settings.get("autocomplete", True) and len(buffer) >= int(
                settings.get("advanced", {}).get("min_word_length_completion", 2)):
            comps = self.completions(buffer, langs, settings, limit=maxs + 3,
                                     sentence_start=cap_start, context=context)
        corrs = []
        if settings.get("autocorrect", True) or settings.get("typo_correction", True) \
                or settings.get("accent_correction", True):
            corrs = self.corrections(buffer, context, langs, settings, limit=3,
                                     sentence_start=cap_start, primary=primary)
        cands: list[dict] = []
        seen = set()
        for c in comps:
            lw = c["word"]
            if lw in seen:
                continue
            seen.add(lw)
            cands.append({"text": c["text"], "word": lw, "lang": c["lang"], "score": c["score"],
                          "kind": "completion", "confidence": 0.0})
        for c in corrs:
            lw = c["word"]
            if lw in seen:
                continue
            seen.add(lw)
            cands.append(dict(c))
        out["candidates"] = cands[:maxs]
        strong_corr = None
        if corrs and settings.get("autocorrect", True):
            topc = corrs[0]
            out["active_correction"] = {
                "word": topc["word"], "text": topc["text"], "lang": topc["lang"],
                "confidence": topc["confidence"], "why": topc["why"], "kind": "correction",
            }
            if topc["confidence"] + 1e-9 >= float(settings.get("autocorrect_threshold", 0.72)):
                strong_corr = topc
        if comps and settings.get("autocomplete", True) and settings.get("accept_completion_on_space", True) \
                and settings.get("inline_completion", True) and strong_corr is None:
            typed_score = self.typed_word_score(buffer, langs, settings)
            top = comps[0]
            real_word = self.typed_is_real_word(buffer, langs)
            if (not real_word) and (typed_score <= 0 or top["score"] > typed_score * 3.0) \
                    and top["word"].startswith(buffer.lower()) and top["word"] != buffer.lower():
                out["active_completion"] = {
                    "word": top["word"], "text": top["text"],
                    "suffix": top["text"][len(buffer):] if len(top["text"]) >= len(buffer) else "",
                    "lang": top["lang"], "kind": "completion", "score": top["score"],
                }
        if strong_corr is not None and cands:
            out["active_completion"] = None
            out["candidates"] = (
                [c for c in cands if c["kind"] == "correction"] +
                [c for c in cands if c["kind"] != "correction"])[:maxs]
        return out

    def accept_autocorrect(self, active: dict | None, settings: dict) -> dict | None:
        if not active:
            return None
        if active.get("kind") == "completion":
            return active if settings.get("accept_completion_on_space", True) \
                and settings.get("inline_completion", True) else None
        th = float(settings.get("autocorrect_threshold", 0.72))
        if active.get("confidence", 0.0) + 1e-9 >= th and active.get("confidence", 0.0) >= float(
                settings.get("panel", {}).get("min_confidence", 0.0)):
            return active
        return None
