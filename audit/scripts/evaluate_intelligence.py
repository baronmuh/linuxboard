#!/usr/bin/env python3
"""Reproducible, independent evaluation of prediction / autocorrection /
personalization quality and latency.

Datasets under audit/data are disjoint from the bundled base models:
  * On the Origin of Species (train/eval halves, English science prose)
  * Great Expectations (unseen English fiction, evaluation only)
  * Le tour du monde en quatre-vingts jours (train/eval halves, French)

Run: /usr/bin/python3 audit/scripts/evaluate_intelligence.py [--json OUT]
"""
from __future__ import annotations

import argparse
import json
import math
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
os.environ.setdefault("GBOARD_BASE_DIR", str(ROOT / "tests" / "fixtures"))
DATA = ROOT / "audit" / "data"

from gboard_linux import config  # noqa: E402
from gboard_linux.engine import TypingSession  # noqa: E402
from gboard_linux.importer import import_text_file  # noqa: E402
from gboard_linux.prediction import PredictionEngine  # noqa: E402
from gboard_linux.store import PersonalStore  # noqa: E402
from gboard_linux.tokenizer import WORD_RE, strip_accents, tokenize  # noqa: E402


def pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, int(len(s) * q))]


def sentences(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def raw_words(sentence: str) -> list[str]:
    return [m.group(0) for m in WORD_RE.finditer(sentence)]


def eval_settings(lang: str, learning: bool = False) -> dict:
    base = config.load_settings()
    base["languages"] = [lang]
    base["primary_language"] = lang
    base["auto_capitalize"] = False
    if not learning:
        base["learning"] = {**base["learning"], "enabled": False}
    return config.validate(base)


def fresh_store(tmp: Path, name: str):
    os.environ["GBOARD_HOME"] = str(tmp / name)
    store = PersonalStore(tmp / name / "personal.db")
    store.reset_learning(keep_manual=False, keep_blocked=False)
    return store


def next_word_metrics(pred: PredictionEngine, settings: dict, sent_list: list[str], lang: str,
                      max_tokens: int = 1200, limit: int = 5) -> dict:
    total = top1 = top5 = 0
    rr = 0.0
    lat = []
    for sent in sent_list:
        words = [w for w, _c in tokenize(sent)]
        if len(words) < 3:
            continue
        for i in range(1, len(words)):
            if total >= max_tokens:
                break
            ctx = words[max(0, i - 4):i]
            target = words[i]
            t0 = time.perf_counter_ns()
            rows = pred.next_words(ctx, [lang], settings, sentence_start=False,
                                   limit=limit, primary=lang)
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
    return {
        "tokens": total,
        "top1": round(top1 / max(1, total), 4),
        "top5": round(top5 / max(1, total), 4),
        "mrr": round(rr / max(1, total), 4),
        "latency_median_ms": round(statistics.median(lat), 4) if lat else 0.0,
        "latency_p95_ms": round(pct(lat, .95), 4),
    }


def clean_context_samples(sent_list: list[str], lang: str, max_tokens: int):
    """Yield (typed_word_lower, context, original_word) for clean held-out text."""
    out = []
    for sent in sent_list:
        words = [w for w, _c in tokenize(sent)]
        for i, w in enumerate(words):
            if len(w) < 2 or not any(ch.isalpha() for ch in w):
                continue
            out.append((w, words[max(0, i - 4):i], i == 0))
            if len(out) >= max_tokens:
                return out
    return out


def false_correction_metrics(pred: PredictionEngine, settings: dict, sent_list: list[str],
                             lang: str, max_tokens: int = 240) -> dict:
    samples = clean_context_samples(sent_list, lang, max_tokens)
    false_typo = false_acc = correct_cap = cap_checked = 0
    changed_examples = []
    for typed, ctx, sstart in samples:
        r = pred.suggest(typed, ctx, sstart, settings, primary=lang)
        active = pred.accept_autocorrect(r.get("active_correction"), settings)
        if not active:
            continue
        w = active.get("word", "").lower()
        if w != typed.lower():
            if active.get("why") == "accent":
                false_acc += 1
            else:
                false_typo += 1
            if len(changed_examples) < 8:
                changed_examples.append([typed, active.get("text") or w, active.get("why")])
        elif active.get("text", w).lower() != typed.lower():
            correct_cap += 1
            cap_checked += 1
    n = len(samples)
    return {
        "words": n,
        "false_corrections": false_typo + false_acc,
        "false_correction_rate": round((false_typo + false_acc) / max(1, n), 4),
        "false_accent_corrections": false_acc,
        "false_typo_corrections": false_typo,
        "examples": changed_examples,
    }


def make_typo(word: str, rng: random.Random) -> str | None:
    if len(word) < 4 or not word.isalpha() or not word.isascii():
        return None
    for _ in range(8):
        op = rng.choice(("swap", "drop", "dup", "sub"))
        i = rng.randrange(1, len(word) - 1)
        if op == "swap":
            cand = word[:i] + word[i + 1] + word[i] + word[i + 2:]
        elif op == "drop":
            cand = word[:i] + word[i + 1:]
        elif op == "dup":
            cand = word[:i] + word[i] + word[i:]
        else:
            c = rng.choice("abcdefghijklmnopqrstuvwxyz")
            cand = word[:i] + c + word[i + 1:]
        if cand != word:
            return cand
    return None


def typo_correction_metrics(pred: PredictionEngine, settings: dict, sent_list: list[str],
                            lang: str, max_tokens: int = 240, seed: int = 20261217) -> dict:
    rng = random.Random(seed)
    pool = []
    for sent in sent_list:
        words = [w for w, _c in tokenize(sent)]
        for i, w in enumerate(words):
            if w.isascii() and w.isalpha() and len(w) >= 4:
                pool.append((w, words[max(0, i - 4):i]))
    rng.shuffle(pool)
    picked = []
    for w, ctx in pool:
        noisy = make_typo(w, rng)
        if noisy:
            picked.append((w, noisy, ctx))
        if len(picked) >= max_tokens:
            break
    correct = wrong = missed = valid_target = 0
    examples = []
    lat = []
    for target, noisy, ctx in picked:
        t0 = time.perf_counter_ns()
        r = pred.suggest(noisy, ctx, False, settings, primary=lang)
        lat.append((time.perf_counter_ns() - t0) / 1e6)
        active = pred.accept_autocorrect(r.get("active_correction"), settings)
        if not active:
            missed += 1
            continue
        w = active.get("word", "").lower()
        if w == target.lower():
            correct += 1
        else:
            wrong += 1
            if len(examples) < 8:
                examples.append([noisy, target, w, active.get("why")])
    attempted = correct + wrong
    return {
        "items": len(picked),
        "correct": correct,
        "wrong": wrong,
        "missed": missed,
        "accuracy_given_correction": round(correct / max(1, attempted), 4),
        "recall": round(correct / max(1, len(picked)), 4),
        "latency_median_ms": round(statistics.median(lat), 4) if lat else 0.0,
        "examples": examples,
    }


def accent_restoration_metrics(pred: PredictionEngine, settings: dict, sent_list: list[str],
                               lang: str, max_items: int = 220) -> dict:
    pool = []
    for sent in sent_list:
        words = [w for w, _c in tokenize(sent)]
        for i, w in enumerate(words):
            if strip_accents(w) != w and len(w) >= 2:
                pool.append((w, words[max(0, i - 4):i]))
    pool = pool[:max_items]
    correct = wrong = missed = ambiguous = 0
    clear_total = clear_correct = clear_wrong = clear_missed = 0
    examples = []
    base = pred.base(lang)
    for target, ctx in pool:
        typed = strip_accents(target)
        # A valid unaccented word is an intentional homograph candidate; record
        # separately from clearly invalid unaccented forms.
        homograph = base.is_word(typed) and (base.word_info(typed) or (0, 0, 0))[2] > 0
        r = pred.suggest(typed, ctx, False, settings, primary=lang)
        active = pred.accept_autocorrect(r.get("active_correction"), settings)
        if active and active.get("word", "").lower() == target.lower() and active.get("why") == "accent":
            correct += 1
            if not homograph:
                clear_correct += 1
        elif active and active.get("word", "").lower() != typed.lower():
            wrong += 1
            if not homograph:
                clear_wrong += 1
            if len(examples) < 8:
                examples.append([typed, target, active.get("word"), active.get("why")])
        else:
            missed += 1
            if homograph:
                ambiguous += 1
            if not homograph:
                clear_missed += 1
        if not homograph:
            clear_total += 1
    return {
        "items": len(pool),
        "correct": correct,
        "wrong": wrong,
        "missed": missed,
        "recall": round(correct / max(1, len(pool)), 4),
        "clear_items": clear_total,
        "clear_correct": clear_correct,
        "clear_wrong": clear_wrong,
        "clear_missed": clear_missed,
        "clear_recall": round(clear_correct / max(1, clear_total), 4),
        "clear_accuracy_given_correction": round(clear_correct / max(1, clear_correct + clear_wrong), 4),
        "homograph_preserved": ambiguous,
        "examples": examples,
    }


def keystroke_metrics(pred: PredictionEngine, store: PersonalStore, settings: dict,
                      sent_list: list[str], lang: str, max_sentences: int = 60) -> dict:
    # Learning off during measurement so the model stays comparable/frozen.
    s_eval = config.validate({**settings, "learning": {**settings.get("learning", {}), "enabled": False}})
    typed_keys = baseline_keys = total_words = correct_words = 0
    completions_used = 0
    lat = []
    for sent in sent_list[:max_sentences]:
        ts = TypingSession(store, s_eval, pred, primary=lang)
        for raw in raw_words(sent):
            target = raw.lower()
            baseline_keys += len(raw) + 1
            used_completion = False
            for idx, ch in enumerate(raw):
                t0 = time.perf_counter_ns()
                ts.handle_char(ch)
                lat.append((time.perf_counter_ns() - t0) / 1e6)
                typed_keys += 1
                ac = ts._suggestion.get("active_completion")
                if ac and tc_match(ac.get("word", ""), target) and idx + 1 < len(raw):
                    used_completion = True
                    break
            t0 = time.perf_counter_ns()
            r = ts.handle_space()
            lat.append((time.perf_counter_ns() - t0) / 1e6)
            typed_keys += 1
            total_words += 1
            committed = (r.get("commit") or "").strip().lower()
            if committed == target:
                correct_words += 1
            if used_completion:
                completions_used += 1
    saved = baseline_keys - typed_keys
    return {
        "sentences": min(len(sent_list), max_sentences),
        "words": total_words,
        "baseline_keys": baseline_keys,
        "typed_keys": typed_keys,
        "keystroke_savings": round(saved / max(1, baseline_keys), 4),
        "completion_words": completions_used,
        "word_accuracy": round(correct_words / max(1, total_words), 4),
        "latency_median_ms": round(statistics.median(lat), 4) if lat else 0.0,
        "latency_p95_ms": round(pct(lat, .95), 4),
    }


def tc_match(candidate: str, target: str) -> bool:
    return candidate.lower() == target.lower()


def type_training_sentences(store: PersonalStore, sent_list: list[str], lang: str, max_sentences: int = 45) -> int:
    """Simulate everyday typing (learning on, assistance off) to learn personal statistics."""
    learn_settings = config.load_settings()
    learn_settings["languages"] = [lang]
    learn_settings["primary_language"] = lang
    for k in ("autocomplete", "accept_completion_on_space", "autocorrect",
              "typo_correction", "accent_correction"):
        learn_settings[k] = False
    learn_settings = config.validate(learn_settings)
    pred = PredictionEngine(store)
    ts = TypingSession(store, learn_settings, pred, primary=lang)
    n = 0
    for sent in sent_list[:max_sentences]:
        for raw in raw_words(sent):
            for ch in raw:
                ts.handle_char(ch)
            ts.handle_space()
            n += 1
    ts._last_surrounding = None
    return n


def run_language(tmp: Path, lang: str, eval_files: list[tuple[str, str]], train_file: str) -> dict:
    result: dict = {"language": lang}
    sent_cache = {name: sentences(DATA / name) for name, _ in eval_files}
    eval_lists = {label: sent_cache[name] for name, label in eval_files}
    train_sents = sentences(DATA / train_file)

    def evaluate_store(label: str, store: PersonalStore, pred_settings: dict,
                       sent_lists: dict[str, list[str]], include_correct: bool = True) -> dict:
        out = {}
        pred = PredictionEngine(store)
        if lang == "en":
            pred.base("en").prepare()
        for name, slist in sent_lists.items():
            m = {
                "next_word": next_word_metrics(pred, pred_settings, slist, lang),
                "keystrokes": keystroke_metrics(pred, store, pred_settings, slist, lang),
            }
            if include_correct:
                m["false_corrections"] = false_correction_metrics(pred, pred_settings, slist, lang)
                if lang == "fr":
                    m["accent_restoration"] = accent_restoration_metrics(pred, pred_settings, slist, lang)
                else:
                    m["typo_correction"] = typo_correction_metrics(pred, pred_settings, slist, lang)
            out[name] = m
        pred.close()
        return out

    # 1) base-only
    store = fresh_store(tmp, f"{lang}_base")
    s_eval = eval_settings(lang, learning=False)
    result["base"] = evaluate_store("base", store, s_eval, eval_lists)
    store.close()

    # 2) dataset import personalization (learn from imported training corpus)
    store = fresh_store(tmp, f"{lang}_import")
    import_text_file(DATA / train_file, lang, store, dataset_name=train_file, timestamp=int(time.time()) - 3600)
    result["imported"] = evaluate_store("import", store, s_eval, eval_lists)
    store.close()

    # 3) everyday-typing personalization (learn from the user's own sentences)
    store = fresh_store(tmp, f"{lang}_typing")
    typed_words = type_training_sentences(store, train_sents, lang)
    result["typed_words"] = typed_words
    first_label = eval_files[0][1]
    result["typed"] = evaluate_store("typed", store, s_eval, {first_label: sent_cache[eval_files[0][0]]},
                                     include_correct=False)
    store.close()
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="gb-eval-"))
    t0 = time.perf_counter()
    cpu0 = time.process_time()
    try:
        res = {
            "en": run_language(tmp, "en", [
                ("en_eval_origin.txt", "origin"),
                ("en_eval_expectations.txt", "expectations"),
            ], "en_train_origin.txt"),
            "fr": run_language(tmp, "fr", [("fr_eval_tour.txt", "tour")], "fr_train_tour.txt"),
        }
        res["elapsed_s"] = round(time.perf_counter() - t0, 2)
        res["cpu_s"] = round(time.process_time() - cpu0, 2)
        res["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
        lines = []
        for lang in ("en", "fr"):
            r = res[lang]
            lines.append(f"== {lang.upper()} ==")
            for phase in ("base", "imported", "typed"):
                if phase not in r:
                    continue
                for name, m in r[phase].items():
                    nw = m["next_word"]
                    ks = m["keystrokes"]
                    extra = ""
                    if "false_corrections" in m:
                        fc = m["false_corrections"]
                        extra += f" false_corr={fc['false_correction_rate']:.3f}"
                    if "typo_correction" in m:
                        tc = m["typo_correction"]
                        extra += f" typo_acc={tc['accuracy_given_correction']:.3f} typo_recall={tc['recall']:.3f}"
                    if "accent_restoration" in m:
                        ac = m["accent_restoration"]
                        extra += (f" accent_clear_recall={ac['clear_recall']:.3f}"
                                  f" accent_clear_precision={ac['clear_accuracy_given_correction']:.3f}"
                                  f" accent_all_recall={ac['recall']:.3f}")
                    lines.append(
                        f"  {phase:8s} {name:14s} nw_top1={nw['top1']:.3f} nw_top5={nw['top5']:.3f} "
                        f"mrr={nw['mrr']:.3f} keys={ks['keystroke_savings']:.3f} "
                        f"key_acc={ks['word_accuracy']:.3f} nw_p50={nw['latency_median_ms']:.3f}ms{extra}")
            if "typed_words" in r:
                lines.append(f"  everyday typing corpus learned: {r['typed_words']} words")
        lines.append(f"elapsed_s={res['elapsed_s']} cpu_s={res['cpu_s']} peak_rss_mb={res['peak_rss_mb']}")
        text = "\n".join(lines) + "\n"
        print(text, end="")
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text, encoding="utf-8")
        if args.json:
            Path(args.json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
