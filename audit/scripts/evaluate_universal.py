#!/usr/bin/env python3
"""Independent universal-language evaluation of the data-driven engine.

For every language in audit/data/multilingual/<code>_{train,eval}.txt:
  * import the disjoint training file into a fresh personal store **without any
    bundled base dictionary** (LINUXBOARD_BASE_DIR points to an empty directory);
  * evaluate next-token prediction (top-1/top-5/MRR, latency) on held-out
    sentences using the language's learned segmentation mode;
  * evaluate learning curves at 10 %, 50 % and 100 % of the training file;
  * for space-delimited languages: completion/keystroke savings, false
    correction rate on clean words, typo-correction precision/recall;
  * for continuous scripts: grapheme-cluster next-token prediction and engine
    direct-commit behaviour;
  * measure import throughput, storage and exact dataset rollback.

Run:
  /usr/bin/python3 audit/scripts/evaluate_universal.py
    [--out audit/evidence/universal/results.txt]
    [--json audit/evidence/universal/results.json]
    [--langs en,fr,...] [--quick]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import resource
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "audit" / "data" / "multilingual"

from linuxboard import config  # noqa: E402
from linuxboard.engine import TypingSession  # noqa: E402
from linuxboard.importer import import_text_file  # noqa: E402
from linuxboard.prediction import PredictionEngine  # noqa: E402
from linuxboard.store import PersonalStore  # noqa: E402
from linuxboard.tokenizer import graphemes, tokenize, is_letter  # noqa: E402

GOLD = {
    "en": "English", "fr": "French", "ar": "Arabic", "zh": "Chinese", "ja": "Japanese",
    "ko": "Korean", "hi": "Hindi", "th": "Thai", "sw": "Swahili", "tr": "Turkish",
    "de": "German", "es": "Spanish", "ru": "Russian", "vi": "Vietnamese",
}


def pct(v, p):
    if not v:
        return 0.0
    s = sorted(v)
    return s[min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))]


def eval_settings(lang: str) -> dict:
    s = config.load_settings()
    s["languages"] = [lang]
    s["primary_language"] = lang
    s["learning"]["enabled"] = False
    return config.validate(s)


def sentences(path: Path):
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def next_token_metrics(pred: PredictionEngine, settings: dict, lang: str, sents: list[str],
                       mode: str, max_tokens: int = 900) -> dict:
    total = top1 = top5 = 0
    rr = 0.0
    lat = []
    for sent in sents:
        units = [w for w, _ in tokenize(sent, mode=mode)]
        if len(units) < 2:
            continue
        for i in range(1, len(units)):
            if total >= max_tokens:
                break
            ctx = units[max(0, i - 4):i]
            target = units[i]
            t0 = time.perf_counter_ns()
            rows = pred.next_words(ctx, [lang], settings, sentence_start=False,
                                   limit=5, primary=lang)
            lat.append((time.perf_counter_ns() - t0) / 1e6)
            ranked = [r["word"].lower() for r in rows]
            total += 1
            if ranked and ranked[0] == target:
                top1 += 1
            if target in ranked:
                top5 += 1
                rr += 1.0 / (ranked.index(target) + 1)
        if total >= max_tokens:
            break
    return {"tokens": total, "top1": round(top1 / max(1, total), 4),
            "top5": round(top5 / max(1, total), 4), "mrr": round(rr / max(1, total), 4),
            "latency_median_ms": round(statistics.median(lat), 4) if lat else 0.0,
            "latency_p95_ms": round(pct(lat, 0.95), 4)}


def clean_samples(sents: list[str], mode: str, limit: int):
    out = []
    for sent in sents:
        units = [w for w, _ in tokenize(sent, mode=mode)]
        for i, u in enumerate(units):
            if len(graphemes(u)) < 2 or not any(is_letter(ch) for ch in u):
                continue
            out.append((u, units[max(0, i - 4):i]))
            if len(out) >= limit:
                return out
    return out


def make_typo(word: str, rng: random.Random, alphabet: str) -> str | None:
    gs = graphemes(word)
    if len(gs) < 3:
        return None
    op = rng.randrange(3)
    i = rng.randrange(len(gs))
    if op == 0:  # delete
        return "".join(gs[:i] + gs[i + 1:])
    if op == 1:  # transpose adjacent
        j = i if i + 1 < len(gs) else i - 1
        if gs[j] == gs[j + 1]:
            return None
        out = list(gs); out[j], out[j + 1] = out[j + 1], out[j]
        return "".join(out)
    # substitute with another learned grapheme
    cands = [c for c in alphabet if c != gs[i] and len(graphemes(c)) == 1]
    if not cands:
        return None
    out = list(gs); out[i] = rng.choice(cands)
    return "".join(out)


def correction_metrics(pred: PredictionEngine, settings: dict, lang: str, sents: list[str],
                       mode: str, limit: int = 160) -> dict:
    rng = random.Random(20261218 ^ (sum(ord(c) for c in lang) << 3))
    alphabet = list(graphemes(pred._alphabet(lang)))
    samples = clean_samples(sents, mode, limit)
    false_total = false_corr = 0
    for word, ctx in samples:
        false_total += 1
        r = pred.suggest(word, ctx, False, settings)
        ac = pred.accept_autocorrect(r.get("active_correction"), settings)
        if ac and ac.get("word", "").lower() != word:
            false_corr += 1
    typo_total = corrected = correct = wrong = 0
    examples = []
    for word, ctx in samples:
        noisy = make_typo(word, rng, alphabet)
        if not noisy or noisy == word:
            continue
        typo_total += 1
        r = pred.suggest(noisy, ctx, False, settings)
        ac = pred.accept_autocorrect(r.get("active_correction"), settings)
        if ac:
            corrected += 1
            if ac.get("word", "").lower() == word:
                correct += 1
            else:
                wrong += 1
                if len(examples) < 3:
                    examples.append([noisy, word, ac.get("word")])
    return {
        "false_correction_rate": round(false_corr / max(1, false_total), 4),
        "false_corrections": false_corr, "clean_samples": false_total,
        "typo_total": typo_total, "typo_corrected": corrected,
        "typo_correct": correct, "typo_wrong": wrong,
        "typo_precision": round(correct / max(1, corrected), 4),
        "typo_recall": round(correct / max(1, typo_total), 4),
        "examples": examples,
    }


def completion_metrics(store: PersonalStore, pred: PredictionEngine, settings: dict,
                       lang: str, sents: list[str], mode: str, max_sentences: int = 30) -> dict:
    """Simulated typing: inline Space completion or one-key panel selection.

    Inline completion (word suggestion shown as preedit suffix, accepted by
    Space) costs no extra key; selecting the correct top panel candidate with
    one key/click also saves typing the remaining graphemes.  Both are reported
    so languages whose short prefixes are themselves valid words are not
    unfairly penalised by the inline-only metric.
    """
    s_eval = config.validate({**settings, "learning": {**settings.get("learning", {}), "enabled": False}})
    typed_keys = baseline_keys = total_words = correct_words = 0
    inline_words = panel_words = 0
    lat = []
    for sent in sents[:max_sentences]:
        units = [w for w, _ in tokenize(sent, mode=mode)]
        ts = TypingSession(store, s_eval, pred, primary=lang)
        for raw in units:
            if not raw:
                continue
            gs = graphemes(raw)
            baseline_keys += len(gs) + 1
            used_inline = used_panel = False
            committed = ""
            for idx, ch in enumerate(gs):
                t0 = time.perf_counter_ns()
                ts.handle_char(ch)
                lat.append((time.perf_counter_ns() - t0) / 1e6)
                typed_keys += 1
                ac = ts._suggestion.get("active_completion")
                if ac and ac.get("word", "").lower() == raw and idx + 1 < len(gs):
                    used_inline = True
                    break
                # Panel candidate acceptance (one key/click) when the correct
                # top suggestion is visible and at least two graphemes remain.
                if len(gs) - (idx + 1) >= 2 and ts.candidates:
                    cand = next((c for c in ts.candidates
                                 if c.get("word", "").lower() == raw and c.get("kind") == "completion"), None)
                    if cand is not None:
                        used_panel = True
                        typed_keys += 1  # one selection key/click instead of the rest
                        r = ts._finish_choice(cand, True, ts.buffer)
                        committed = (r.get("commit") or "").strip().lower()
                        break
            if used_inline:
                t0 = time.perf_counter_ns()
                r = ts.handle_space()
                lat.append((time.perf_counter_ns() - t0) / 1e6)
                typed_keys += 1
                committed = (r.get("commit") or "").strip().lower()
            if not used_inline and not used_panel:
                t0 = time.perf_counter_ns()
                r = ts.handle_space()
                lat.append((time.perf_counter_ns() - t0) / 1e6)
                typed_keys += 1
                committed = (r.get("commit") or "").strip().lower()
            total_words += 1
            if committed == raw:
                correct_words += 1
            if used_inline:
                inline_words += 1
            if used_panel:
                panel_words += 1
    saved = baseline_keys - typed_keys
    return {"words": total_words, "keystroke_savings": round(saved / max(1, baseline_keys), 4),
            "word_accuracy": round(correct_words / max(1, total_words), 4),
            "completion_words": inline_words + panel_words,
            "inline_completions": inline_words, "panel_completions": panel_words,
            "latency_median_ms": round(statistics.median(lat), 4) if lat else 0.0,
            "latency_p95_ms": round(pct(lat, 0.95), 4)}


def run_language(lang: str, quick: bool) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix=f"gbuniv-{lang}-"))
    os.environ["LINUXBOARD_HOME"] = str(tmp)
    # No bundled base dictionaries: every statistic must come from the import.
    empty_base = tmp / "empty_base"; empty_base.mkdir()
    os.environ["LINUXBOARD_BASE_DIR"] = str(empty_base)
    store = PersonalStore()
    train_path = DATA / f"{lang}_train.txt"
    eval_path = DATA / f"{lang}_eval.txt"
    t0 = time.perf_counter()
    res = import_text_file(train_path, lang, store, dataset_name=f"{lang}_train.txt")
    import_s = time.perf_counter() - t0
    mode = store.language_mode(lang)
    profile = store.language_profile(lang)
    settings = eval_settings(lang)
    pred = PredictionEngine(store)
    sents = sentences(eval_path)
    nw = next_token_metrics(pred, settings, lang, sents, mode, max_tokens=900)
    out = {
        "lang": lang, "name": GOLD.get(lang, lang), "mode": mode,
        "script": str(profile.get("script", "") or ""),
        "import": {"tokens": int(res.get("tokens", 0)), "seconds": round(import_s, 3),
                   "tokens_per_second": int(res.get("tokens", 0) / max(0.001, import_s)),
                   "db_bytes": int(store.con.execute("PRAGMA page_count").fetchone()[0]) * int(
                       store.con.execute("PRAGMA page_size").fetchone()[0])},
        "next_unit": nw,
    }
    if mode == "word":
        out["completion"] = completion_metrics(store, pred, settings, lang, sents, mode,
                                               max_sentences=15 if quick else 30)
        out["correction"] = correction_metrics(pred, settings, lang, sents, mode,
                                               limit=70 if quick else 160)
    else:
        # Continuous-script engine smoke/behaviour check: first typed grapheme is
        # committed directly and next-grapheme predictions follow.
        probe_sent = next((s for s in sents if len(list(tokenize(s, mode=mode))) >= 3), "")
        units = [w for w, _ in tokenize(probe_sent, mode=mode)]
        ts = TypingSession(store, settings, pred, primary=lang)
        r = ts.handle_char(units[0]) if units else {"consume": False, "commit": None, "ui": {}}
        out["continuous_commit"] = {
            "first_unit": units[0] if units else "", "consume": bool(r.get("consume")),
            "commit": r.get("commit"),
            "candidates": [c.get("word") for c in (r.get("ui", {}).get("candidates") or [])[:5]],
        }
    if not quick and lang in ("en", "fr", "ar", "zh", "ja", "th", "tr", "sw"):
        # Learning curve on fresh stores (disjoint eval consistently).
        curve = {}
        raw_text = train_path.read_text(encoding="utf-8")
        for frac in (0.1, 0.5, 1.0):
            sub = tmp / f"curve_{int(frac*100)}"
            sub.mkdir()
            os.environ["LINUXBOARD_HOME"] = str(sub)
            os.environ["LINUXBOARD_BASE_DIR"] = str(empty_base)
            st2 = PersonalStore()
            p2 = sub / "part.txt"
            p2.write_text(raw_text[: max(1000, int(len(raw_text) * frac))], encoding="utf-8")
            import_text_file(p2, lang, st2, dataset_name=f"part_{frac}.txt")
            pr2 = PredictionEngine(st2)
            curve[str(frac)] = next_token_metrics(pr2, eval_settings(lang), lang, sents,
                                                   st2.language_mode(lang), max_tokens=500)
            pr2.close(); st2.close()
        out["learning_curve"] = curve
    # Exact rollback check: removing the dataset returns sampled word counts to 0.
    dss = store.list_datasets()
    if dss:
        did = dss[0]["id"]
        top = store.top_words(lang, 5)
        t0 = time.perf_counter()
        rr = store.remove_dataset(did)
        rb_s = time.perf_counter() - t0
        remaining = sum(store.word_counts(lang, w)[0] for w, _ in top)
        out["rollback"] = {"seconds": round(rb_s, 4), "events": rr.get("events", 0),
                           "remaining_import_counts": remaining}
    pred.close(); store.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "audit" / "evidence" / "universal" / "results.txt"))
    ap.add_argument("--json", default=str(ROOT / "audit" / "evidence" / "universal" / "results.json"))
    ap.add_argument("--langs", default="en,fr,ar,zh,ja,ko,hi,th,sw,tr,de,es,ru,vi")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    langs = [l.strip() for l in args.langs.split(",") if l.strip()]
    results = {"generated_at": int(time.time()), "base_models_used": False,
               "source": "audit/data/multilingual (Tatoeba; disjoint train/eval, see manifest.json)",
               "languages": {}}
    lines = []
    for lang in langs:
        r = run_language(lang, args.quick)
        results["languages"][lang] = r
        line = (f"{lang:2s} {r['name']:18s} {r['mode']:10s} tok={r['import']['tokens']:6d} "
                f"{r['import']['tokens_per_second']:7d} tok/s db={r['import']['db_bytes']/1e6:5.2f}MB "
                f"top1={r['next_unit']['top1']:.3f} top5={r['next_unit']['top5']:.3f} "
                f"mrr={r['next_unit']['mrr']:.3f} p50={r['next_unit']['latency_median_ms']:.3f}ms")
        if "completion" in r:
            line += (f" keys={r['completion']['keystroke_savings']:.3f} "
                     f"false={r['correction']['false_correction_rate']:.3f} "
                     f"typo_p={r['correction']['typo_precision']:.3f} typo_r={r['correction']['typo_recall']:.3f}")
        if "continuous_commit" in r:
            line += f" commit_ok={r['continuous_commit']['consume'] and r['continuous_commit']['commit'] == r['continuous_commit']['first_unit']}"
        lines.append(line)
        print(line, flush=True)
    results["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines) + f"\npeak_rss_mb={results['peak_rss_mb']}\n", encoding="utf-8")
    Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
