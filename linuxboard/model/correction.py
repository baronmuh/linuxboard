from __future__ import annotations

from .common import *  # noqa: F401,F403
from .edit_distance import _bounded_edit_distance


class CorrectionMixin:
    @staticmethod
    def _correction_word_like(word: str) -> bool:
        return (bool(word) and word == word.strip(CONNECTORS) and any(is_letter(ch) for ch in word) and all(
            is_letter(ch) or is_mark(ch) or ch in CONNECTORS for ch in word))


    def _alphabet(self, lang: str) -> str:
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
        return self.store._personal_spelling_model(lang)


    def _spell_logprob(self, lang: str, word: str, personal_model=None) -> float:
        base = self.base(lang)
        if base.total_freq > 0:
            return base.spelling_logprob(word)
        model = personal_model if personal_model is not None else self._personal_spell_model(lang)
        return model.log_probability(word)


    def _edits1(self, word: str, lang: str, personal_lexicon=None) -> dict[str, float]:
        base = self.base(lang)
        lexicon = personal_lexicon if personal_lexicon is not None else self.store._personal_lexicon(lang)
        out = lexicon.candidates(word)
        if base.total_freq <= 0:
            return out
        alpha = list(dict.fromkeys(graphemes(base.alphabet())))
        units = graphemes(word)

        def add(cand: str, cost: float):
            if cand == word or len(cand) > 64 or not base.is_word(cand):
                return
            prev = out.get(cand)
            if prev is None or cost < prev:
                out[cand] = cost

        n = len(units)
        for i in range(n):
            a, b = units[:i], units[i + 1:]
            add("".join(a + b), 0.85)
            if i + 1 < n and units[i] != units[i + 1]:
                swapped = units[:i] + [units[i + 1], units[i]] + units[i + 2:]
                add("".join(swapped), 0.7)
            for c in alpha:
                if c == units[i]:
                    continue
                add("".join(a + [c] + b), 1.0)
        for i in range(n + 1):
            a, b = units[:i], units[i:]
            for c in alpha:
                if i < n and c == units[i]:
                    continue
                add("".join(a + [c] + b), 0.9)
        return out


    def _contextual_multi_edit_candidates(self, typed: str, lang: str, context: list[str],
                                          settings: dict) -> dict[str, float]:
        typed_units = graphemes(typed)
        maximum_distance = 2
        if not context or len(typed_units) <= 2 * maximum_distance:
            return {}
        model = self._context_model(lang, context, settings)
        contextual_words = {word for prepared, _normalizer, _confidence in model
                            for _weight, counts, _inverse_total in prepared for word in counts
                            if word and not word.startswith("<")}
        candidates = {}
        for word in contextual_words:
            candidate_units = graphemes(word)
            distance = _bounded_edit_distance(typed_units, candidate_units, maximum_distance)
            if distance == maximum_distance and self._context_boost(lang, word, context, settings) > 0.0:
                candidates[word] = float(distance)
        return candidates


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
        ac_on = bool(settings.get("accent_correction", True))
        tc_on = bool(settings.get("typo_correction", True))
        pool: dict[str, dict] = {}
        keep_best = None
        now = _now()
        typed_fold = fold_key(typed)
        typed_compact = compact_key(typed)
        for lang in langs:
            typed_spell = None
            personal_spell = None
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

            if ac_on or tc_on:
                variant_cost = VALID_VARIANT_COST if exists else VARIANT_COST
                personal_lexicon = self.store._personal_lexicon(lang)
                seen_alias = set()
                if ac_on:
                    accent_variants = {word for word, *_evidence in base.alias_variants(0, typed_fold, 16)}
                    accent_variants.update(personal_lexicon.aliases(typed, include_plain=not exists))
                    if not exists and base.is_word(typed_fold):
                        accent_variants.add(typed_fold)
                    for word in sorted(accent_variants):
                        if word != typed:
                            add_cand(word, variant_cost, "accent")
                            seen_alias.add(word)
                compact_variants = {word for word, *_evidence in base.alias_variants(1, typed_compact, 16)}
                compact_variants.update(personal_lexicon.aliases(typed, compact=True, include_plain=not exists))
                if not exists and base.is_word(typed_compact):
                    compact_variants.add(typed_compact)
                for word in sorted(compact_variants):
                    if word == typed or word in seen_alias:
                        continue
                    if fold_key(word) == typed_fold:
                        if ac_on:
                            add_cand(word, variant_cost, "accent")
                    elif tc_on:
                        add_cand(word, variant_cost + 0.1, "contraction")

            if tc_on and not exists:
                for w, cost in self._edits1(typed, lang, personal_lexicon).items():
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

            if tc_on and not exists and not cands:
                for word, cost in self._contextual_multi_edit_candidates(typed, lang, context, settings).items():
                    if fold_key(word) == typed_fold:
                        if ac_on:
                            add_cand(word, VARIANT_COST, "accent")
                    elif compact_key(word) == typed_compact:
                        add_cand(word, VARIANT_COST + 0.1, "contraction")
                    else:
                        add_cand(word, cost, "typo")

            if typed == typed.lower() and self._correction_word_like(typed):
                cap_prob, cap_ev = self._case_probability(lang, typed, settings)
                if cap_ev >= CAP_MIN_EVIDENCE and cap_prob >= CAP_MIN_PROB:
                    add_cand(typed, 0.0, "capitalization", cap_prob=cap_prob)

            if not cands:
                continue
            allw = list(cands.keys())
            lookup_words = allw + ([typed] if typed not in cands else [])
            candidate_statistics = self.store._correction_candidate_statistics(lang, typed, lookup_words)
            for word, statistics in candidate_statistics.items():
                self._counts_cache[(lang, word, self._cache_version)] = statistics[:3]
            prelim: list[dict] = []
            for w, meta in cands.items():
                if w in blocked:
                    continue
                info = base.word_info(w)
                imp, learn, last, acc, rej, delib = candidate_statistics[w]
                is_manual = w in manual
                if not info and not (imp or learn) and not is_manual:
                    continue
                freq = self._word_base_score(lang, w, settings, now, info=info,
                                             pers=(imp, learn, last), manual=manual)
                if freq <= 0 and meta["why"] != "capitalization":
                    continue
                if meta["why"] == "capitalization":
                    freq = max(freq, self._word_base_score(lang, typed, settings, now, manual=manual))
                auto_ok = (delib == 0 and not (rej >= 2 and acc == 0)
                           and (meta["cost"] < 2.0 or acc > rej))
                bias = 0.25 * min(acc, 8) - 0.22 * min(rej, 8)
                if typed_spell is None:
                    if base.total_freq <= 0:
                        personal_spell = self._personal_spell_model(lang)
                    typed_spell = self._spell_logprob(lang, typed, personal_spell)
                spell_diff = self._spell_logprob(lang, w, personal_spell) - typed_spell if w != typed else 0.0
                base_score = (math.log1p(max(0.0, freq))
                              - EDIT_WEIGHT * meta["cost"]
                              + (CHAR_WEIGHT if base.total_freq > 0 else PERSONAL_CHAR_WEIGHT) * spell_diff
                              + bias)
                if meta["why"] == "capitalization":
                    p = min(max(float(meta.get("cap_prob", 0.9)), 1e-4), 1.0 - 1e-4)
                    base_score += math.log(p / (1.0 - p))
                prelim.append({"word": w, "lang": lang, "score": float(base_score),
                               "cost": float(meta["cost"]), "why": meta["why"],
                               "freq": float(freq), "bias": float(bias),
                               "accepted": acc, "rejected": rej, "base": bool(info),
                               "deliberate_rejected": delib, "auto_ok": bool(auto_ok)})
            if context:
                for candidate in prelim:
                    boost = max(0.0, min(4.0, self._context_boost(lang, candidate["word"], context, settings)))
                    candidate["score"] += CONTEXT_WEIGHT * boost
            prelim.sort(key=lambda c: c["score"], reverse=True)
            for ent in prelim[:12]:
                prev = pool.get(ent["word"])
                if prev is None or ent["score"] > prev["score"]:
                    pool[ent["word"]] = ent
        return pool, keep_best


    def corrections(self, buffer: str, context: list[str], langs: list[str], settings: dict,
                    limit: int = 5, sentence_start: bool = False, primary: str = "en") -> list[dict]:
        typed = buffer.lower()
        if not typed or not self._correction_word_like(typed):
            return []
        if len(graphemes(typed)) < 2 and not any(self.typed_is_real_word(typed, [l]) for l in langs):
            return []
        if not (settings.get("autocorrect", True) or settings.get("accent_correction", True)
                or settings.get("typo_correction", True)):
            return []
        self.sync(settings)
        key = ("corr", buffer, tuple(context[-4:]), tuple(langs), sentence_start, primary, self._cache_version)
        cached = self._correction_cache.get(key)
        if cached is not None:
            return [dict(c) for c in cached[:limit]]
        ctx_lang = self.context_lang(context, langs, primary)
        pool, keep_best = self._collect_correction_candidates(
            typed, langs, settings, context, ctx_lang, sentence_start)
        if not pool:
            if len(self._correction_cache) >= 300:
                self._correction_cache.clear()
            self._correction_cache[key] = []
            return []
        scored = sorted(pool.values(), key=lambda c: c["score"], reverse=True)[:12]
        maxs = scored[0]["score"]
        masses = [math.exp(max(-30.0, c["score"] - maxs)) for c in scored]
        corr_mass = sum(masses)
        if keep_best is not None:
            keep_mass = math.exp(max(-30.0, keep_best["score"] - maxs))
        else:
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
                "kind": "correction", "auto_ok": bool(c.get("auto_ok", True)),
            })
        self._correction_cache[key] = out
        if len(self._correction_cache) > 300:
            self._correction_cache.clear()
        return [dict(c) for c in out[:limit]]


    def suggest(self, buffer: str, context: list[str], sentence_start: bool, settings: dict,
                primary: str = "en") -> dict:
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
        auto_corrs = [c for c in corrs if c.get("auto_ok", True)]
        if corrs and self.store.deliberate_rejection_for_wrong(langs, buffer.lower()):
            auto_corrs = []
        if auto_corrs and settings.get("autocorrect", True):
            topc = auto_corrs[0]
            out["active_correction"] = {
                "word": topc["word"], "text": topc["text"], "lang": topc["lang"],
                "confidence": topc["confidence"], "why": topc["why"], "kind": "correction",
                "auto_ok": True,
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
        if not active.get("auto_ok", True):
            return None
        th = float(settings.get("autocorrect_threshold", 0.72))
        if active.get("confidence", 0.0) + 1e-9 >= th and active.get("confidence", 0.0) >= float(
                settings.get("panel", {}).get("min_confidence", 0.0)):
            return active
        return None

