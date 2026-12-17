#!/usr/bin/env python3
"""Ablation of combined statistical components under identical held-out data.

Measures the contribution of:
  * skip-gram association term in next-token prediction (ASSOC_WEIGHT);
  * context PMI in ranking completion candidates (CONTEXT_WEIGHT);
  * char n-gram spelling model in typo ranking (CHAR_WEIGHT).
Import-only languages (no bundled base model) from audit/data/multilingual.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "audit" / "scripts"))
import evaluate_universal as eu  # noqa: E402
import gboard_linux.prediction as pr  # noqa: E402
import gboard_linux.model.common as pr_common  # noqa: E402
from gboard_linux.model import completion as pr_completion, correction as pr_correction, statistics as pr_statistics  # noqa: E402
from gboard_linux.importer import import_text_file  # noqa: E402
from gboard_linux.store import PersonalStore  # noqa: E402


def set_weight(name, value):
    for mod in (pr_common, pr_statistics, pr_completion, pr_correction):
        if hasattr(mod, name):
            setattr(mod, name, value)


def main():
    langs_nw = ["en", "fr", "tr", "sw", "de", "ar"]
    langs_cmp = ["en", "tr", "hi", "de"]
    langs_corr = ["en", "fr", "tr", "ar", "de"]

    def build(lang):
        tmp = Path(tempfile.mkdtemp(prefix=f"gbabl-{lang}-")); os.environ["GBOARD_HOME"] = str(tmp)
        os.environ["GBOARD_BASE_DIR"] = str(tmp / "empty"); (tmp / "empty").mkdir()
        st = PersonalStore(); import_text_file(eu.DATA / f"{lang}_train.txt", lang, st, dataset_name="t")
        return tmp, st

    results = {"next_word": {}, "completion": {}, "correction": {}}
    for lang in langs_nw:
        tmp, st = build(lang)
        s = eu.eval_settings(lang); sents = eu.sentences(eu.DATA / f"{lang}_eval.txt")
        row = {}
        for label, aw in (("with_skipgram", 0.1), ("no_skipgram", 0.0)):
            pr_common.ASSOC_WEIGHT = aw
            pred = pr.PredictionEngine(st)
            m = eu.next_token_metrics(pred, s, lang, sents, st.language_mode(lang), max_tokens=900)
            pred.close()
            row[label] = {k: m[k] for k in ("top1", "top5", "mrr")}
        set_weight("ASSOC_WEIGHT", 0.1)
        results["next_word"][lang] = row
        st.close(); shutil.rmtree(tmp, ignore_errors=True)
        print("next_word", lang, row, flush=True)

    for lang in langs_cmp:
        tmp, st = build(lang)
        s = eu.eval_settings(lang); sents = eu.sentences(eu.DATA / f"{lang}_eval.txt")
        row = {}
        for label, cw in (("with_context", 0.6), ("no_context", 0.0)):
            pr_common.CONTEXT_WEIGHT = cw
            pred = pr.PredictionEngine(st)
            m = eu.completion_metrics(st, pred, s, lang, sents, st.language_mode(lang), max_sentences=30)
            pred.close()
            row[label] = {k: m[k] for k in ("keystroke_savings", "completion_words", "inline_completions", "panel_completions")}
        set_weight("CONTEXT_WEIGHT", 0.6)
        results["completion"][lang] = row
        st.close(); shutil.rmtree(tmp, ignore_errors=True)
        print("completion", lang, row, flush=True)

    for lang in langs_corr:
        tmp, st = build(lang)
        s = eu.eval_settings(lang); sents = eu.sentences(eu.DATA / f"{lang}_eval.txt")
        row = {}
        for label, chw in (("with_charmodel", 0.45), ("no_charmodel", 0.0)):
            pr_common.CHAR_WEIGHT = chw
            pred = pr.PredictionEngine(st)
            m = eu.correction_metrics(pred, s, lang, sents, st.language_mode(lang), limit=160)
            pred.close()
            row[label] = {k: m[k] for k in ("typo_precision", "typo_recall", "false_correction_rate")}
        set_weight("CHAR_WEIGHT", 0.45)
        results["correction"][lang] = row
        st.close(); shutil.rmtree(tmp, ignore_errors=True)
        print("correction", lang, row, flush=True)

    outdir = ROOT / "audit" / "evidence" / "universal"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "ablation_components.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
