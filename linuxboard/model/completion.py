from __future__ import annotations

from .common import *  # noqa: F401,F403


class CompletionMixin:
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
        depth = self._depth(settings)
        now = _now()
        blocked = set()
        for lang in langs:
            blocked |= self.store.blocked_set(lang)
        per_lang: list[dict] = []
        for lang in langs:
            base = self.base(lang)
            manual = self.store.manual_set(lang)
            candidate_words = {word for word, _frequency in base.prefix(prefix, depth)}
            candidate_words.update(word for word, *_counts in self.store.prefix_words(lang, prefix, depth))
            if context:
                for order in (2, 3, 4):
                    context_data = self._ctx_source_data(lang, self._ctx_for_next(context, order - 1),
                                                         order, settings)
                    if context_data:
                        for _weight, counts, _total, _unique in context_data[0]:
                            candidate_words.update(word for word in counts if word.startswith(prefix))
            candidate_words = {word for word in candidate_words
                               if word != prefix and len(word) > len(prefix) and word not in blocked}
            self._prefetch_counts(lang, candidate_words)
            context_model = self._context_model(lang, context, settings) if context else ()
            base_weight = self._base_weight(settings)
            prior_weight = self._unigram_base_weight(lang, settings)
            for word in sorted(candidate_words):
                base_info = base.word_info(word)
                base_frequency = base_info[0] if base_info else 0.0
                imported_count, learned_count, last_used = self._personal_counts(lang, word)
                personal_score = self._personal_score(imported_count, learned_count, last_used, settings, now)
                if word in manual:
                    personal_score = max(personal_score, 1.0)
                score = base_frequency * base_weight + personal_score
                if score <= 0:
                    continue
                ranking_mass = base_frequency * prior_weight + personal_score
                rank_score = math.log1p(ranking_mass)
                if context_model:
                    context_boost = self._context_boost(lang, word, context, settings)
                    rank_score += 0.75 * context_boost
                per_lang.append({"word": word, "lang": lang, "score": score, "base": base_frequency,
                                 "personal": personal_score, "rank_score": rank_score})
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
            if len(out) == 40:
                break
            out.append({
                "word": w, "lang": ent["lang"], "score": float(ent["score"]),
                "base": float(ent.get("base", 0.0)), "personal": float(ent.get("personal", 0.0)),
                "text": self.display_word(w, ent["lang"], sentence_start, buffer if typed_upper else None),
            })
        self._completion_cache[key] = out
        if len(self._completion_cache) > 400:
            self._completion_cache.clear()
        return [dict(c) for c in out[:limit]]


    def typed_word_score(self, buffer: str, langs: list[str], settings: dict) -> float:
        self.sync(settings)
        w = buffer.lower()
        best = 0.0
        for lang in langs:
            info = self.base(lang).word_info(w)
            base_score = info[0] * self._base_weight(settings) if info else 0.0
            imported_count, learned_count, last_used = self._personal_counts(lang, w)
            personal_score = self._personal_score(imported_count, learned_count, last_used, settings)
            score = base_score + personal_score
            if w in self.store.manual_set(lang):
                score = max(score, 1.0)
            best = max(best, score)
        return best


    def typed_is_real_word(self, buffer: str, langs: list[str]) -> bool:
        w = buffer.lower()
        for lang in langs:
            b = self.base(lang)
            info = b.word_info(w)
            if info and info[2] > 0:
                return True
            imp, learn = self.store.word_counts(lang, w)
            min_count = 2 if getattr(b, "total_freq", 0.0) > 0 else 1
            if imp + learn >= min_count:
                return True
            if w in self.store.manual_set(lang):
                return True
        return False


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
        language_votes = self._lang_votes(context, langs) if len(langs) > 1 else {}
        language_evidence = {lang: language_votes.get(lang, 0.0) + (1.0 if lang == primary else 0.5)
                             for lang in langs}
        total_language_evidence = sum(language_evidence.values())
        import_weight = self._import_weight(settings)
        personal_weight = self._personal_boost(settings)
        blocked = set()
        for lang in langs:
            blocked |= self.store.blocked_set(lang)
        all_scores: dict[str, dict] = {}
        for lang in langs:
            model = self._context_model(lang, context, settings)
            candidate_words = {word for prepared, _normalizer, _confidence in model
                               for _weight, counts, _inverse_total in prepared for word in counts}
            backoff_mass = math.prod(1.0 - confidence for _prepared, _normalizer, confidence in model)
            if (not any(word and not word.startswith("<") for word in candidate_words)
                    or backoff_mass >= 1.0 / (max(1, limit) + 1)):
                candidate_words.update(word for word, _probability in self._top_unigram(lang, settings, 60))
            association_counts = {}
            if len(context) >= 2 and (import_weight or personal_weight):
                for row in self.store.associations_after(lang, context[-2], 60):
                    weighted_count = int(row["import_count"]) * import_weight + int(row["learn_count"]) * personal_weight
                    if weighted_count > 0:
                        association_counts[row["b"]] = weighted_count
            association_total = sum(association_counts.values())
            association_reliability = association_total / (association_total + len(association_counts) + ORDER_SMOOTH_K)
            association_mix = ASSOC_WEIGHT * association_reliability * backoff_mass
            candidate_words.update(association_counts)
            self._prefetch_counts(lang, candidate_words)
            language_weight = language_evidence[lang] / total_language_evidence
            for word in candidate_words:
                if not word or word in blocked or word.startswith("<"):
                    continue
                probability = self._next_prob_model(lang, word, model, settings)
                association_probability = association_counts.get(word, 0.0) / association_total if association_total else 0.0
                score = language_weight * ((1.0 - association_mix) * probability
                                           + association_mix * association_probability)
                if score <= 1e-12:
                    continue
                entry = all_scores.get(word)
                if entry is None:
                    all_scores[word] = {"word": word, "lang": lang, "score": score, "best_language_score": score}
                else:
                    entry["score"] += score
                    if score > entry["best_language_score"]:
                        entry["lang"] = lang
                        entry["best_language_score"] = score
        ranked = sorted(all_scores.values(), key=lambda candidate: (-candidate["score"], candidate["word"]))[:30]
        for lang in {candidate["lang"] for candidate in ranked}:
            self._prefetch_case(lang, [candidate["word"] for candidate in ranked if candidate["lang"] == lang])
        out = [{"word": candidate["word"], "lang": candidate["lang"], "score": float(candidate["score"]),
                "text": self.display_word(candidate["word"], candidate["lang"], cap_start),
                "kind": "prediction", "confidence": float(candidate["score"])} for candidate in ranked]
        self._next_cache[ctx_key] = out
        if len(self._next_cache) > 300:
            self._next_cache.clear()
        return [dict(c) for c in out[:limit]]

