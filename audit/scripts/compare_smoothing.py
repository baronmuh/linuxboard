#!/usr/bin/env python3
"""Compare smoothing/backoff variants under identical import-only conditions.

Variants:
  * witten_bell_K<k> — pooled source mixture + recursive interpolation
    lambda = T/(T+U+K) (current architecture).
  * absolute_D<d> — mixture of absolute-discounted source distributions:
    p(w) = sum_s w_s [max(c_s(w)-D,0)/T_s + lower_s * p_lower(w)].
The evaluation imports each language's disjoint training file into a fresh
store with no bundled base dictionary and measures held-out next-token top-1,
top-5, MRR and latency.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "audit" / "scripts"))
DATA = ROOT / "audit" / "data" / "multilingual"
import evaluate_universal as eu  # noqa: E402
import gboard_linux.prediction as pr  # noqa: E402
import gboard_linux.model.common as pr_common  # noqa: E402
from gboard_linux.model import completion as pr_completion, correction as pr_correction, statistics as pr_statistics  # noqa: E402
from gboard_linux.importer import import_text_file  # noqa: E402
from gboard_linux.store import PersonalStore  # noqa: E402


class AbsoluteEngine(pr.PredictionEngine):
    DISCOUNT = 0.75

    def _context_model(self, lang, context, settings):
        key = (lang, tuple(context[-4:]), self._cache_version)
        cached = self._context_models.get(key)
        if cached is not None:
            return cached
        parts = []
        D = float(self.DISCOUNT)
        for ord_ in (2, 3, 4):
            data = self._ctx_source_data(lang, self._ctx_for_next(context, ord_ - 1), ord_, settings)
            if not data:
                continue
            sources, weight_sum, total_eff, unique_eff = data
            if weight_sum <= 0:
                continue
            inv_ws = 1.0 / weight_sum
            prepared = []
            lower_mix = 0.0
            for sw, counts, total, _uniq in sources:
                if total <= 0:
                    continue
                inv_total = 1.0 / total
                kept = 0.0
                for c in counts.values():
                    if c > D:
                        kept += c - D
                lower_s = max(0.0, 1.0 - kept * inv_total)
                lower_mix += sw * inv_ws * lower_s
                prepared.append((sw, counts, inv_total))
            if not prepared:
                continue
            parts.append((tuple(prepared), inv_ws, D, lower_mix))
        model = tuple(parts)
        self._context_models[key] = model
        if len(self._context_models) > 500:
            self._context_models.clear()
        return model

    def _next_prob_model(self, lang, word, model, settings):
        w = word.lower()
        p = self._unigram_prob(lang, w, settings)
        for prepared, inv_ws, D, lower_mix in model:
            kept = 0.0
            for sw, counts, inv_total in prepared:
                c = counts.get(w, 0.0)
                if c > D:
                    kept += sw * (c - D) * inv_total
            p = kept * inv_ws + lower_mix * p
        return max(p, 1e-12)


def eval_variant(lang, store, engine_cls, label):
    pred = engine_cls(store)
    s = eu.eval_settings(lang)
    sents = eu.sentences(DATA / f"{lang}_eval.txt")
    m = eu.next_token_metrics(pred, s, lang, sents, store.language_mode(lang), max_tokens=900)
    pred.close()
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", default="en,fr,ar,de,tr,es")
    ap.add_argument("--out", default=str(ROOT / "audit" / "evidence" / "universal" / "smoothing_comparison.txt"))
    ap.add_argument("--json", default=str(ROOT / "audit" / "evidence" / "universal" / "smoothing_comparison.json"))
    args = ap.parse_args()
    langs = [l.strip() for l in args.langs.split(",") if l.strip()]
    variants = []
    for k in (1.0, 4.0, 8.0):
        variants.append((f"witten_bell_K{k:g}", None, {"ORDER_SMOOTH_K": k}))
    for d in (0.25, 0.5, 0.75, 1.0):
        variants.append((f"absolute_D{d:g}", AbsoluteEngine, {"DISCOUNT": d}))
    rows = {}
    lines = []
    stores = {}
    for lang in langs:
        tmp = Path(tempfile.mkdtemp(prefix=f"gbcmp-{lang}-")); os.environ["GBOARD_HOME"] = str(tmp)
        os.environ["GBOARD_BASE_DIR"] = str(tmp / "empty"); (tmp / "empty").mkdir()
        st = PersonalStore(); import_text_file(DATA / f"{lang}_train.txt", lang, st, dataset_name="t")
        stores[lang] = (tmp, st)
    for label, cls, params in variants:
        old = {}
        targets = (pr_common, pr_statistics, pr_completion, pr_correction)
        for attr, val in params.items():
            if cls is None:
                old[attr] = []
                for target in targets:
                    if hasattr(target, attr):
                        old[attr].append((target, getattr(target, attr)))
                        setattr(target, attr, val)
        per = {}
        for lang in langs:
            tmp, st = stores[lang]
            if cls is AbsoluteEngine:
                cls.DISCOUNT = params["DISCOUNT"]
            # fresh engine + cache per variant
            per[lang] = eval_variant(lang, st, cls or pr.PredictionEngine, label)
        for attr, pairs in old.items():
            for target, val in pairs:
                setattr(target, attr, val)
        rows[label] = per
        mean = sum(v["mrr"] for v in per.values()) / max(1, len(per))
        mean5 = sum(v["top5"] for v in per.values()) / max(1, len(per))
        line = f"{label:18s} " + " ".join(f"{l}:{per[l]['top1']:.3f}/{per[l]['top5']:.3f}/{per[l]['mrr']:.3f}" for l in langs)
        lines.append(line); print(line + f"  mean_top5={mean5:.4f} mean_mrr={mean:.4f}", flush=True)
    for tmp, st in stores.values():
        st.close(); shutil.rmtree(tmp, ignore_errors=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(args.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
