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

