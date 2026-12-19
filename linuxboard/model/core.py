from __future__ import annotations

from pathlib import Path

from .common import *  # noqa: F401,F403
from .language import LanguageMixin
from .statistics import StatisticsMixin
from .completion import CompletionMixin
from .correction import CorrectionMixin


class PredictionEngine(LanguageMixin, StatisticsMixin, CompletionMixin, CorrectionMixin):
    def __init__(self, store: PersonalStore, base_dir=None):
        self.store = store
        self.base_dir = Path(base_dir) if base_dir is not None else None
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
        self._data_version = -1
        self._local_store_revision = (-1, -1)
        self._sig = None
        self._last_settings: dict | None = None
        # PRAGMA data_version for every batch; coalesce those invalidations.
        self._cache_version = 0
        self._pending_external = False
        self._last_external_check = 0.0
        self._last_external_apply = 0.0
        self._external_grace_s = 2.0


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
        self._local_store_revision = (self.store.con.total_changes, self.store._mutation_revision)


    def sync(self, settings: dict) -> None:
        sig = self._settings_signature(settings)
        local_store_revision = (self.store.con.total_changes, self.store._mutation_revision)
        if sig != self._sig or local_store_revision != self._local_store_revision:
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
        learned_score = float(learn) * pb
        if learn > 0 and last_used:
            learned_score *= self._recency(last_used, settings, _now() if now is None else now)
        return float(imp) * iw + learned_score


    @staticmethod
    def _recency(last_used: int, settings: dict, now: float) -> float:
        if not last_used:
            return 1.0
        half = max(0.5, float(settings.get("advanced", {}).get("recency_half_life_days", 14.0)))
        age_days = max(0.0, (now - last_used) / 86400.0)
        return 1.0 + RECENCY_BOOST * math.exp(-math.log(2.0) * age_days / half)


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

