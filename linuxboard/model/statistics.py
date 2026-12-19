from __future__ import annotations

from .common import *  # noqa: F401,F403


class StatisticsMixin:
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


    def _unigram_base_weight(self, lang: str, settings: dict) -> float:
        base_weight = self._base_weight(settings)
        base_total = self.base(lang).total_freq
        if BASE_PRIOR_MULTIPLIER <= 0.0 or not base_weight or base_total <= 0.0:
            return base_weight
        imported_total, learned_total = self._unigram_total(lang)
        if imported_total * self._import_weight(settings) + learned_total * self._personal_boost(settings) <= 0:
            return base_weight
        prior_mass = BASE_PRIOR_MULTIPLIER * math.sqrt(base_total)
        return base_weight * min(1.0, prior_mass / base_total)


    def _unigram_model(self, lang: str, settings: dict):
        key = (lang, self._cache_version)
        cached = self._unigram_models.get(key)
        if cached is not None:
            return cached
        base = self.bases.get(lang) or self.base(lang)
        imp_total, learn_total = self._unigram_total(lang)
        bw = self._unigram_base_weight(lang, settings)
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


    def _ctx_for_next(self, context: list[str], k: int) -> list[str]:
        if len(context) >= k:
            return context[-k:]
        return ["<s>"] * (k - len(context)) + context


    def _ctx_source_data(self, lang: str, ctx_list: list[str], ord_: int, settings: dict):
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
            if len(self._ctx_cache) >= 600:
                self._ctx_cache.clear()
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
        return self._next_prob_model(lang, word, self._context_model(lang, context, settings), settings)


    def _context_boost(self, lang: str, word: str, context: list[str], settings: dict) -> float:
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

