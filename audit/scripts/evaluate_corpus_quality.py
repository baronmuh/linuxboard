#!/usr/bin/env python3
"""Experimental validation of dataset characteristics requested by the prompt.

Starting from the same English Tatoeba training text, create variants that
mirror common AI-generated dataset failure modes and measure held-out
next-token, completion and correction quality with an import-only engine:

  natural        original coherent, varied running text
  word_list      unique vocabulary only, no sentences/context
  repetitive     a small subset repeated to the same volume
  shuffled       sentence words randomly shuffled (no natural syntax)
  rare_heavy     frequent words replaced by rare/long invented tokens
  low_diversity  short template sentences with one slot varied

Results are evidence for the corpus-quality guidance in dataset_prompt.py.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "audit" / "scripts"))
import evaluate_universal as eu  # noqa: E402
from linuxboard.importer import import_text_file  # noqa: E402
from linuxboard.prediction import PredictionEngine  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402

LANG = "en"


def build_variants(text: str) -> dict[str, str]:
    sents = [s.strip() for s in text.splitlines() if s.strip()]
    words = [w for w, _ in eu.tokenize(text, mode="word")] if hasattr(eu, "tokenize") else []
    from linuxboard.tokenizer import tokenize
    words = [w for w, _ in tokenize(text, mode="word")]
    target_words = len(words)
    out = {"natural": text}
    # Word list: same vocabulary volume, no sentences or context.
    uniq = list(dict.fromkeys(words))
    out["word_list"] = "\n".join(uniq)
    # Repetitive: cycle a small subset to the same word count.
    subset = sents[: max(10, len(sents) // 20)]
    rep, n = [], 0
    while n < target_words and subset:
        for s in subset:
            rep.append(s); n += len(s.split())
    out["repetitive"] = "\n".join(rep[: len(sents)])
    # Shuffled: preserves bag of words but destroys syntax/associations.
    rng = random.Random(7)
    shuf = []
    for s in sents:
        parts = s.split()
        rng.shuffle(parts)
        shuf.append(" ".join(parts))
    out["shuffled"] = "\n".join(shuf)
    # Rare-heavy: replace 55 % of tokens with rare/long barely-repeated forms.
    rng = random.Random(11)
    rare_pool = [f"zq{rng.randrange(10**6):06d}x" for _ in range(12000)]
    rare_heavy = []
    ri = 0
    for s in sents:
        parts = []
        for w in s.split():
            if rng.random() < 0.55:
                parts.append(rare_pool[ri % len(rare_pool)]); ri += 1
            else:
                parts.append(w)
        rare_heavy.append(" ".join(parts))
    out["rare_heavy"] = "\n".join(rare_heavy)
    # Low diversity template.
    tmpl = []
    for i in range(len(sents)):
        tmpl.append(f"This is sentence number {i} about the same topic again.")
    out["low_diversity"] = "\n".join(tmpl)
    return out


def main():
    text = (eu.DATA / f"{LANG}_train.txt").read_text(encoding="utf-8")
    variants = build_variants(text)
    sents = eu.sentences(eu.DATA / f"{LANG}_eval.txt")
    results = {}
    for name, body in variants.items():
        tmp = Path(tempfile.mkdtemp(prefix=f"gbqual-{name}-"))
        os.environ["LINUXBOARD_HOME"] = str(tmp)
        os.environ["LINUXBOARD_BASE_DIR"] = str(tmp / "empty"); (tmp / "empty").mkdir()
        st = PersonalStore()
        path = tmp / f"{name}.txt"; path.write_text(body, encoding="utf-8")
        imp = import_text_file(path, LANG, st, dataset_name=name)
        s = eu.eval_settings(LANG)
        pred = PredictionEngine(st)
        nw = eu.next_token_metrics(pred, s, LANG, sents, "word", max_tokens=900)
        cmp = eu.completion_metrics(st, pred, s, LANG, sents, "word", max_sentences=20)
        corr = eu.correction_metrics(pred, s, LANG, sents, "word", limit=120)
        pred.close(); st.close(); shutil.rmtree(tmp, ignore_errors=True)
        results[name] = {
            "tokens": int(imp.get("tokens", 0)),
            "next_top1": nw["top1"], "next_top5": nw["top5"], "next_mrr": nw["mrr"],
            "keystroke_savings": cmp["keystroke_savings"],
            "typo_precision": corr["typo_precision"], "typo_recall": corr["typo_recall"],
            "false_correction_rate": corr["false_correction_rate"],
        }
        print(f"{name:14s} " + " ".join(f"{k}={v}" for k, v in results[name].items()), flush=True)
    outdir = ROOT / "audit" / "evidence" / "universal"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "corpus_quality_experiment.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    lines = [f"{k:14s} top1={v['next_top1']:.3f} top5={v['next_top5']:.3f} mrr={v['next_mrr']:.3f} "
             f"keys={v['keystroke_savings']:.3f} typo_p={v['typo_precision']:.3f} typo_r={v['typo_recall']:.3f}"
             for k, v in results.items()]
    (outdir / "corpus_quality_experiment.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
