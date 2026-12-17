#!/usr/bin/env python3
"""Learning-curve / scaling experiment with much larger import-only corpora.

For selected languages, draws up to ~1,000,000 characters of additional Tatoeba
sentences (strictly excluding every sentence in the held-out eval file) and
measures held-out next-token quality at 12.5 %, 50 % and 100 % of that larger
training set, plus import throughput, DB size and latency.
"""
from __future__ import annotations

import bz2
import json
import os
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "audit" / "scripts"))
import evaluate_universal as eu  # noqa: E402
from prepare_multilingual_data import LANGS, download, read_sentences  # noqa: E402
from linuxboard.importer import import_text_file  # noqa: E402
from linuxboard.prediction import PredictionEngine  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402

CACHE = Path("/workspace/hermes/cache/scratch/tatoeba")


def larger_train(lang: str, target_chars: int = 1_000_000) -> str:
    code = LANGS[lang][0]
    sents = read_sentences(download(code, CACHE), limit_lines=300000)
    evalset = set(eu.sentences(eu.DATA / f"{lang}_eval.txt"))
    rng = random.Random(12345 + len(lang))
    rng.shuffle(sents)
    out, chars = [], 0
    for s in sents:
        if s in evalset:
            continue
        out.append(s); chars += len(s) + 1
        if chars >= target_chars:
            break
    return "\n".join(out) + "\n"


def main():
    langs = ["en", "tr", "ko", "de"]
    results = {}
    for lang in langs:
        base_text = larger_train(lang)
        evalset = set(eu.sentences(eu.DATA / f"{lang}_eval.txt"))
        # Safety: no eval sentence in training.
        assert not any(s in evalset for s in base_text.splitlines())
        row = {}
        for frac in (0.125, 0.5, 1.0):
            tmp = Path(tempfile.mkdtemp(prefix=f"gscale-{lang}-"))
            os.environ["LINUXBOARD_HOME"] = str(tmp)
            os.environ["LINUXBOARD_BASE_DIR"] = str(tmp / "empty"); (tmp / "empty").mkdir()
            st = PersonalStore()
            p = tmp / "train.txt"
            p.write_text(base_text[: max(2000, int(len(base_text) * frac))], encoding="utf-8")
            t0 = time.perf_counter()
            imp = import_text_file(p, lang, st, dataset_name="scale.txt")
            secs = time.perf_counter() - t0
            pred = PredictionEngine(st)
            m = eu.next_token_metrics(pred, eu.eval_settings(lang), lang,
                                      eu.sentences(eu.DATA / f"{lang}_eval.txt"),
                                      st.language_mode(lang), max_tokens=900)
            pred.close()
            row[str(frac)] = {
                "chars": p.stat().st_size, "tokens": int(imp.get("tokens", 0)),
                "import_seconds": round(secs, 2),
                "tokens_per_second": int(imp.get("tokens", 0) / max(0.001, secs)),
                "db_bytes": int(st.con.execute("PRAGMA page_count").fetchone()[0]) * 4096,
                "top1": m["top1"], "top5": m["top5"], "mrr": m["mrr"],
                "latency_median_ms": m["latency_median_ms"],
            }
            st.close(); shutil.rmtree(tmp, ignore_errors=True)
            print(lang, frac, row[str(frac)], flush=True)
        results[lang] = row
    outdir = ROOT / "audit" / "evidence" / "universal"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "scaling_experiment.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
