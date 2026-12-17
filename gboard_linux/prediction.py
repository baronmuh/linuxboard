"""Context-aware prediction engine.

Pure Python, deterministic and local.  Combines the read-only base models with
the user's personal statistics and exposes word completions, next-word
predictions and autocorrection candidates with calibrated confidence.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from typing import Any

from .base import BaseModel
from .store import PersonalStore
from .tokenizer import strip_accents

ALPHABET = "abcdefghijklmnopqrstuvwxyz"
FR_EXTRA = "àâäçéèêëîïôöùûüÿœæ"
QWEERTY_ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
AZERTY_ROWS = ["azertyuiop", "qsdfghjklm", "wxcvbn"]


def _adjacency_map(rows):
    adj = defaultdict(set)
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            for rr in (r - 1, r, r + 1):
                if 0 <= rr < len(rows):
                    for cc in (c - 1, c, c + 1):
                        if 0 <= cc < len(rows[rr]) and (rr != r or cc != c):
                            adj[ch].add(rows[rr][cc])
    return adj


ADJ_EN = _adjacency_map(QWEERTY_ROWS)
ADJ_FR = _adjacency_map(AZERTY_ROWS)
ACCENTED_CHARS = set(FR_EXTRA)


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
        self._ctx_cache: dict[tuple, tuple[dict[str, float], float]] = {}
        self._data_version = -1
        self._sig = None
        self._last_settings: dict | None = None
        # Stable generation number used in cache keys.  External writers such
        # as a running corpus import bump PRAGMA data_version for every batch;
        # recomputing every cache on each 40 ms batch would make typing stutter.
        # We therefore apply external invalidations at most once every couple
        # of seconds, while the user's own edits invalidate immediately.
        self._cache_version = 0
        self._pending_external = False
        self._last_external_check = 0.0
        self._last_external_apply = 0.0
        self._external_grace_s = 2.0

    # ------------------------------------------------------------- lifecycle
    def base(self, lang: str) -> BaseModel:
        b = self.bases.get(lang)
        if b is None:
            b = BaseModel(lang, self.base_dir / f"base_{lang}.db" if self.base_dir else None)
            self.bases[lang] = b
        return b

    def close(self) -> None:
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
        self._cache_version += 1

    def sync(self, settings: dict) -> None:
        """Drop caches when settings changed or another process wrote the DB.

        External writes are coalesced with a short grace period so a continuous
        background import cannot force a cold recomputation on every keystroke.
        """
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

    # --------------------------------------------------------------- helpers
    def _personal_score(self, imp: int, learn: int, last_used: int, settings: dict,
                        now: float | None = None) -> float:
        adv = settings.get("advanced", {})
        lrn = settings.get("learning", {})
        pb = float(adv.get("personal_boost", 2.0))
        iw = float(lrn.get("import_weight", 1.0))
        score = float(imp) * iw + float(learn) * pb
        if learn > 0 and last_used:
            now = _now() if now is None else now
            half = max(0.5, float(adv.get("recency_half_life_days", 14.0)))
            age_days = max(0.0, (now - last_used) / 86400.0)
            score *= 1.0 + 0.5 * math.exp(-age_days / half)
        return score

    def _base_weight(self, settings: dict) -> float:
        return float(settings.get("advanced", {}).get("base_weight", 1.0))

    def canonical(self, word: str, lang: str) -> bool:
        try:
            return self.base(lang).canonical_case(word)
        except Exception:
            return False

    def display_word(self, word: str, lang: str, sentence_start: bool = False,
                     typed: str | None = None) -> str:
        if not word:
            return word
        if typed and len(typed) > 1 and typed.isupper() and typed.isalpha():
            return word.upper()
        caps = sentence_start or (typed is not None and typed[:1].isupper()) or self.canonical(word, lang)
        if not caps:
            # English first-person pronoun forms are always capitalised.
            if lang == "en" and word == "i":
                return "I"
            if lang == "fr" and word == "je" and sentence_start:
                return "Je"
            return word
        out = word[:1].upper() + word[1:]
        return out

    @staticmethod
    def has_accent(word: str) -> bool:
        return strip_accents(word) != word

    def context_lang(self, context_words: list[str], langs: list[str], primary: str = "en") -> str:
        if len(langs) == 1:
            return langs[0]
        votes: dict[str, float] = defaultdict(float)
        for i, w in enumerate(reversed(context_words[-4:])):
            weight = 1.0 / (i + 1)
            if any(ch in ACCENTED_CHARS for ch in w):
                votes["fr"] += weight * 2.5
                continue
            for lang in langs:
                try:
                    info = self.base(lang).word_info(w)
                except Exception:
                    info = None
                if not info:
                    continue
                freq, caps, corpus = info
                if corpus > 0:
                    votes[lang] += weight * (1.0 + min(1.0, math.log1p(corpus) / 10.0))
                else:
                    votes[lang] += weight * 0.03
        if votes:
            best = max(votes, key=votes.get)
            if votes[best] >= 0.5:
                return best
        return primary if primary in langs else langs[0]

    def guess_lang(self, word: str, context_words: list[str], langs: list[str], primary: str = "en") -> str:
        if len(langs) == 1:
            return langs[0]
        w = word.lower()
        if any(ch in ACCENTED_CHARS for ch in w):
            return "fr" if "fr" in langs else langs[0]
        has_en = has_fr = False
        try:
            has_en = self.base("en").is_word(w) if "en" in langs else False
        except Exception:
            pass
        try:
            has_fr = self.base("fr").is_word(w) if "fr" in langs else False
        except Exception:
            pass
        if has_en and not has_fr:
            return "en"
        if has_fr and not has_en:
            return "fr"
        return self.context_lang(context_words, langs, primary)

    # ------------------------------------------------------------ completion
    def _depth(self, settings: dict) -> int:
        try:
            return max(8, min(400, int(settings.get("advanced", {}).get("max_candidates", 48))))
        except (TypeError, ValueError):
            return 48

    def _prefix_key(self, langs, prefix, settings):
        return (tuple(langs), prefix, settings.get("max_suggestions", 5),
                settings.get("advanced", {}).get("base_weight"), settings.get("learning", {}).get("import_weight"),
                settings.get("advanced", {}).get("personal_boost"), self._depth(settings))

    def completions(self, buffer: str, langs: list[str], settings: dict, limit: int = 8,
                    sentence_start: bool = False) -> list[dict]:
        prefix = buffer.lower()
        if not prefix or not all(ch.isalpha() or ch in "'’-" for ch in prefix):
            return []
        self.sync(settings)
        key = (self._prefix_key(langs, prefix, settings), buffer, sentence_start, self._cache_version)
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
            for w, imp, learn, last in self.store.prefix_words(lang, prefix, depth):
                ent = merged.get(w)
                if ent is None:
                    ent = {"word": w, "lang": lang, "score": 0.0, "base": 0.0, "personal": 0.0}
                    merged[w] = ent
                ps = self._personal_score(imp, learn, last, settings, now)
                if w in manual:
                    ps = max(ps, 1.0)
                ent["score"] += ps
                ent["personal"] += ps
            for w, ent in merged.items():
                if w == prefix or len(w) <= len(prefix) or w in blocked:
                    continue
                per_lang.append(ent)
        per_lang.sort(key=lambda c: c["score"], reverse=True)
        typed_upper = buffer[:1].isupper()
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
        the base corpus, learned, imported or manually added).  Frequency-list
        noise such as ``dev`` (no corpus attestation) does not count."""
        w = buffer.lower()
        for lang in langs:
            info = self.base(lang).word_info(w)
            if info and info[2] > 0:
                return True
            imp, learn = self.store.word_counts(lang, w)
            if imp + learn >= 2:
                return True
            if w in self.store.manual_set(lang):
                return True
        return False

    # ----------------------------------------------------------- next words
    def _ctx_for_next(self, context: list[str], k: int) -> list[str]:
        if len(context) >= k:
            return context[-k:]
        return ["<s>"] * (k - len(context)) + context

    def _ctx_distribution(self, lang: str, ctx_list: list[str], ord_: int) -> tuple[dict[str, float], float]:
        ctx = " ".join(ctx_list)
        key = (lang, ord_, ctx, self._cache_version)
        cached = self._ctx_cache.get(key)
        if cached is not None:
            return cached
        settings = self._last_settings or {}
        bw = self._base_weight(settings)
        pb = float(settings.get("advanced", {}).get("personal_boost", 2.0))
        iw = float(settings.get("learning", {}).get("import_weight", 1.0))
        count_limit = max(20, min(100, self._depth(settings)))
        dist: dict[str, float] = {}
        base = self.base(lang)
        for w, c in base.ngram_counts(ord_, ctx, count_limit):
            dist[w] = dist.get(w, 0.0) + c * bw
        for w, imp, learn, _last in self.store.next_word_counts(lang, ord_, ctx, count_limit):
            dist[w] = dist.get(w, 0.0) + imp * iw + learn * pb
        imp_total, learn_total = self.store.next_word_totals(lang, ord_, ctx)
        total = base.ngram_total(ord_, ctx) * bw + imp_total * iw + learn_total * pb
        res = (dist, total)
        self._ctx_cache[key] = res
        if len(self._ctx_cache) > 600:
            self._ctx_cache.clear()
        return res

    def next_words(self, context: list[str], langs: list[str], settings: dict,
                   sentence_start: bool = False, limit: int = 8,
                   primary: str = "en") -> list[dict]:
        if not settings.get("next_word_predictions", True):
            return []
        self.sync(settings)
        context = [w.lower() for w in context if w and w not in ("<s>", "</s>")]
        cap_start = bool(sentence_start and settings.get("auto_capitalize", False))
        ctx_key = (tuple(context[-4:]), tuple(langs), cap_start, limit, primary, self._cache_version)
        cached = self._next_cache.get(ctx_key)
        if cached is not None:
            return [dict(c) for c in cached[:limit]]
        ctx_lang = self.context_lang(context, langs, primary)
        priors = {2: 0.15, 3: 0.30, 4: 0.55}
        blocked = set()
        for lang in langs:
            blocked |= self.store.blocked_set(lang)
        all_scores: dict[str, dict] = {}
        for lang in langs:
            lang_scores: dict[str, float] = defaultdict(float)
            available_orders = []
            for ord_ in (2, 3, 4):
                k = ord_ - 1
                ctx_list = self._ctx_for_next(context, k)
                dist, total = self._ctx_distribution(lang, ctx_list, ord_)
                if total > 0 and dist:
                    available_orders.append((ord_, dist, total))
            if available_orders:
                wsum = sum(priors[o] for o, _, _ in available_orders)
                for ord_, dist, total in available_orders:
                    factor = priors[ord_] / wsum
                    for w, c in dist.items():
                        lang_scores[w] += factor * (c / total)
            # Skip-gram association (the word two positions back)
            if len(context) >= 2:
                prev2 = context[-2]
                rows = self.store.associations_after(lang, prev2, max(10, min(50, self._depth(settings))))
                tot_a = sum(int(r["import_count"]) + int(r["learn_count"]) for r in rows)
                if tot_a > 0:
                    for r in rows:
                        lang_scores[r["b"]] += 0.05 * (int(r["import_count"]) + int(r["learn_count"])) / tot_a
            weight = 1.0 if lang == ctx_lang else 0.4
            for w, sc in lang_scores.items():
                if not w or w in blocked or w.startswith("<") or w == "</s>":
                    continue
                ent = all_scores.get(w)
                if ent is None or sc * weight > ent["score"]:
                    all_scores[w] = {"word": w, "lang": lang, "score": sc * weight}
        out = []
        for w, ent in all_scores.items():
            if ent["score"] <= 0:
                continue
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
    def _alphabet(self, lang: str) -> str:
        return ALPHABET + (FR_EXTRA if lang == "fr" else "") + "'"

    @staticmethod
    def _correction_word_like(word: str) -> bool:
        """Letters plus internal apostrophes/hyphens (French elision, compounds)."""
        return bool(word) and any(ch.isalpha() for ch in word) and all(
            ch.isalpha() or ch in "'-" for ch in word)

    def _edits1(self, word: str, lang: str) -> dict[str, float]:
        """Generate strings within one edit of ``word`` with edit costs."""
        alpha = self._alphabet(lang)
        adj = ADJ_FR if lang == "fr" else ADJ_EN
        out: dict[str, float] = {}

        def add(cand: str, cost: float):
            if cand == word or len(cand) > 40:
                return
            prev = out.get(cand)
            if prev is None or cost < prev:
                out[cand] = cost

        n = len(word)
        for i in range(n):
            a, b = word[:i], word[i + 1:]
            add(a + b, 0.85)  # deletion (typed an extra character)
            if i + 1 < n:
                add(word[:i] + word[i + 1] + word[i] + word[i + 2:], 0.7)  # transposition
            for c in alpha:
                if c == word[i]:
                    continue
                cost = 0.5 if c in adj.get(word[i], ()) else 1.0
                if c == "'":
                    cost = 0.45
                add(a + c + b, cost)  # substitution
        for i in range(n + 1):
            a, b = word[:i], word[i:]
            for c in alpha:
                if i < n and c == word[i]:
                    continue
                add(a + c + b, 0.5 if c == "'" else 0.9)  # insertion (typed a missing character)
        return out

    def _context_candidate_boost(self, lang: str, context: list[str], cand: str, settings: dict) -> float:
        boost = 0.0
        weights = {2: 0.55, 3: 0.75, 4: 1.0}
        for ord_ in (2, 3, 4):
            k = ord_ - 1
            ctx_list = self._ctx_for_next(context, k)
            dist, total = self._ctx_distribution(lang, ctx_list, ord_)
            c = dist.get(cand)
            if c and c > 0:
                boost += weights[ord_] * math.log1p(c)
        return boost

    def _batch_candidates(self, typed: str, langs: list[str], settings: dict,
                          context: list[str], ctx_lang: str) -> list[tuple[str, dict]]:
        """Collect correction candidates from all active languages.

        Returns a list of (lang, {word: score-ish dict}).
        """
        self.sync(settings)
        ac = settings.get("accent_correction", True)
        tc = settings.get("typo_correction", True)
        why: dict[str, str] = {}
        blocks: dict[str, set] = {}
        collect: list[tuple[str, dict[str, dict]]] = []
        valid_any = False
        valid_by_lang: dict[str, bool] = {}
        # Exact dictionary membership
        for lang in langs:
            base = self.base(lang)
            imp, learn = self.store.word_counts(lang, typed)
            # A single ad-hoc commit (for example the word the user escaped
            # instead of accepting a correction) does not make a misspelling
            # part of the vocabulary; two independent uses do.
            exists = base.is_word(typed) or (imp + learn) >= 2 or typed in self.store.manual_set(lang)
            valid_by_lang[lang] = exists
            if exists:
                valid_any = True
        for lang in langs:
            base = self.base(lang)
            cands: dict[str, dict] = {}
            accent_mode = bool(ac and lang == "fr" and not self.has_accent(typed)
                               and self._correction_word_like(typed))
            # If the word is valid in the context language, do not guess a
            # French accent variant from another language.  When it is only
            # valid in French (often an unaccented corpus entry such as
            # "etre"), accent restoration is still allowed in bilingual mode.
            if accent_mode and lang != ctx_lang and valid_any and valid_by_lang.get(ctx_lang, False):
                # Both languages consider the typed form valid.  Keep the
                # context language unless its word is vanishingly rare and a
                # much more frequent accented French form exists ({"etre" 1 vs
                # "être" 21848}); this restores obvious French accents without
                # turning English words like "resume" into "résumé".
                allow = False
                try:
                    ctx_base = self.base(ctx_lang) if ctx_lang in langs else None
                    info_ctx = ctx_base.word_info(typed) if ctx_base else None
                    if info_ctx and info_ctx[0] <= 5.0:
                        variants = self.base("fr").deaccent_variants(typed, 4)
                        if variants and variants[0][1] > max(50.0, info_ctx[0] * 500.0):
                            allow = True
                except Exception:
                    allow = False
                if not allow:
                    accent_mode = False
            # In bilingual mode, do not offer typo/accent candidates from a
            # language the context does not point to when the typed word is
            # already valid in another active language.
            if valid_any and not valid_by_lang.get(lang, False) and lang != ctx_lang:
                continue
            if valid_by_lang.get(lang, False):
                # A word that is already valid is normally left alone.  The two
                # safe exceptions are French accent restoration (context-gated)
                # and English contractions whose apostrophe was dropped.
                if lang == "en" and typed == "i" and settings.get("autocorrect", True):
                    cands["i"] = {"cost": 0.0, "why": "capitalization"}
                if accent_mode:
                    for w, freq in base.deaccent_variants(typed, 16):
                        if w != typed:
                            cands[w] = {"cost": 0.45, "why": "accent"}
                elif tc and lang == "en" and "'" not in typed:
                    tinfo = base.word_info(typed)
                    tfreq = tinfo[0] * self._base_weight(settings) if tinfo else 0.0
                    for v, vfreq, vcorpus in base.apostrophe_variants(typed):
                        if tinfo is None or (tinfo[2] <= 20 and vfreq >= max(1.0, tfreq) * 1.5):
                            cands.setdefault(v, {"cost": 0.55, "why": "contraction"})
                if not cands:
                    continue
            else:
                if tc or accent_mode:
                    if tc:
                        for cand, cost in self._edits1(typed, lang).items():
                            cands.setdefault(cand, {"cost": cost, "why": "typo"})
                    if accent_mode:
                        for w, freq in base.deaccent_variants(typed, 16):
                            if w != typed:
                                cost = 0.45 if w not in cands else min(0.45, cands[w]["cost"])
                                cands[w] = {"cost": cost, "why": "accent"}
            if not cands:
                continue
            # Membership + counts lookup
            allw = list(cands.keys())
            pers = self.store.words_counts_batch(lang, allw)
            manual = self.store.manual_set(lang)
            blocked = self.store.blocked_set(lang)
            filtered: dict[str, dict] = {}
            for w, meta in cands.items():
                info = base.word_info(w)
                imp, learn, last = pers.get(w, (0, 0, 0))
                is_manual = w in manual
                if w in blocked:
                    continue
                if not info and not (imp or learn) and not is_manual:
                    continue
                if w == typed and meta["why"] != "capitalization":
                    continue
                freq = 0.0
                if info:
                    freq += info[0] * self._base_weight(settings)
                freq += self._personal_score(imp, learn, last, settings)
                if is_manual:
                    freq = max(freq, 1.0)
                if freq <= 0 and meta["why"] != "capitalization":
                    continue
                ambiguous = False
                if valid_by_lang.get(lang, False) and meta.get("why") == "accent":
                    # The typed form is itself a word in this language (e.g.
                    # "mange", "la", "ou", "sais").  Offering the accented
                    # homograph is helpful in the panel, but silently replacing
                    # a correctly spelled word corrupts ordinary sentences.
                    # Only auto-accept when the unaccented form is effectively
                    # absent from the French corpus and the accented form is
                    # clearly established (être, déjà, ça, l'école…).
                    tinfo = base.word_info(typed)
                    vinfo = base.word_info(w)
                    tcorpus = int(tinfo[2]) if tinfo else 0
                    vcorpus = int(vinfo[2]) if vinfo else 0
                    if tcorpus > 0 and not (tcorpus <= 2 and vcorpus >= 20):
                        ambiguous = True
                acc, rej = self.store.correction_bias(lang, typed, w)
                if rej >= 3 and acc == 0:
                    continue
                bias = 0.35 * min(acc, 8) - 0.22 * min(rej, 8)
                logfreq = math.log1p(freq)
                score = logfreq - float(meta["cost"]) * 0.85 + bias
                filtered[w] = {"word": w, "lang": lang, "cost": meta["cost"], "why": meta["why"],
                               "freq": freq, "bias": bias, "score": score, "accepted": acc, "rejected": rej,
                               "base": bool(info), "ambiguous": ambiguous}
            if filtered:
                collect.append((lang, filtered))
        return collect

    def corrections(self, buffer: str, context: list[str], langs: list[str], settings: dict,
                    limit: int = 5, sentence_start: bool = False, primary: str = "en") -> list[dict]:
        typed = buffer.lower()
        if not typed or (len(typed) < 2 and typed != "i") or not self._correction_word_like(typed):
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
        collect = self._batch_candidates(typed, langs, settings, context, ctx_lang)
        pool: dict[str, dict] = {}
        for lang, filtered in collect:
            # pre-rank without context, then refine top candidates with context
            prelim = sorted(filtered.values(), key=lambda c: c["score"], reverse=True)[:14]
            for c in prelim:
                c["score"] += self._context_candidate_boost(lang, context, c["word"], settings)
                prev = pool.get(c["word"])
                if prev is None or c["score"] > prev["score"]:
                    pool[c["word"]] = c
        if not pool:
            self._correction_cache[key] = []
            return []
        scored = sorted(pool.values(), key=lambda c: c["score"], reverse=True)[:12]
        maxs = scored[0]["score"]
        scored = [c for c in scored if c["score"] >= maxs - 6.0]
        total = 0.0
        for c in scored:
            c["_mass"] = math.exp(max(-30.0, c["score"] - maxs))
            total += c["_mass"]
        out = []
        for c in scored:
            conf = c["_mass"] / total if total > 0 else 0.0
            if c.get("ambiguous"):
                # Keep it selectable in the panel, never auto-applied on Space.
                conf = 0.0
            out.append({
                "word": c["word"], "lang": c["lang"], "score": float(c["score"]),
                "confidence": float(conf), "why": c["why"], "cost": float(c["cost"]),
                "text": self.display_word(c["word"], c["lang"], sentence_start, buffer if buffer[:1].isupper() else None),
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
                # Nothing to condition on yet: a blank field or the blank start
                # of a sentence stays quiet instead of showing generic "I/the".
                return out
            preds = self.next_words(context, langs, settings, sentence_start=sentence_start,
                                    limit=maxs, primary=primary)
            out["candidates"] = preds
            return out
        comps = []
        if settings.get("autocomplete", True) and len(buffer) >= int(
                settings.get("advanced", {}).get("min_word_length_completion", 2)):
            comps = self.completions(buffer, langs, settings, limit=maxs + 3, sentence_start=cap_start)
        corrs = []
        if settings.get("autocorrect", True) or settings.get("typo_correction", True) \
                or settings.get("accent_correction", True):
            corrs = self.corrections(buffer, context, langs, settings, limit=3,
                                     sentence_start=cap_start, primary=primary)
        # Build the panel list: completions first, then corrections.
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
        # Active automatic completion: only when the buffer is not already a
        # word of the vocabulary (we never replace a valid typed word on Space
        # unless the completion is far more frequent than the typed word, e.g.
        # "dev" -> "development").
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
            # Real words are never silently replaced by a longer completion;
            # un-attested fragments ("dev") get inline completion.  Automatic
            # Space acceptance requires the inline suffix to be visible: when
            # "Show completion inline" is off, completions stay selectable in
            # the panel (Tab/Enter/click) but Space never changes the word
            # invisibly.
            if (not real_word) and (typed_score <= 0 or top["score"] > typed_score * 3.0) \
                    and top["word"].startswith(buffer.lower()) and top["word"] != buffer.lower():
                out["active_completion"] = {
                    "word": top["word"], "text": top["text"],
                    "suffix": top["text"][len(buffer):] if len(top["text"]) >= len(buffer) else "",
                    "lang": top["lang"], "kind": "completion", "score": top["score"],
                }
        # When a strong correction exists, show it first; otherwise completions
        # lead the panel.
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
