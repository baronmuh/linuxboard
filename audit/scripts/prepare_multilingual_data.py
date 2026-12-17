#!/usr/bin/env python3
"""Prepare deterministic multilingual train/eval corpora from Tatoeba exports.

Source: https://downloads.tatoeba.org/exports/per_language/<code>/<code>_sentences.tsv.bz2
Tatoeba sentences are licensed CC BY 2.0 FR (see https://tatoeba.org/en/terms_of_use).
The script only samples/de-duplicates sentences and writes disjoint train/eval
files; no model or tokenizer is involved.  Run with:

    python3 audit/scripts/prepare_multilingual_data.py [CACHE_DIR]

CACHE_DIR must contain <code>.tsv.bz2 files; when omitted they are downloaded
with urllib from Tatoeba.  Output: audit/data/multilingual/<code>_{train,eval}.txt
and manifest.json.
"""
from __future__ import annotations

import bz2
import hashlib
import json
import random
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "audit" / "data" / "multilingual"
LANGS = {
    "en": ("eng", "English", "Latin", "ltr", True, True),
    "fr": ("fra", "French", "Latin", "ltr", True, True),
    "ar": ("ara", "Arabic", "Arabic", "rtl", True, True),
    "zh": ("cmn", "Chinese (Mandarin)", "Han", "ltr", False, False),
    "ja": ("jpn", "Japanese", "Han/Kana", "ltr", False, False),
    "ko": ("kor", "Korean", "Hangul", "ltr", True, True),
    "hi": ("hin", "Hindi", "Devanagari", "ltr", True, False),
    "th": ("tha", "Thai", "Thai", "ltr", False, False),
    "sw": ("swh", "Swahili", "Latin", "ltr", True, True),
    "tr": ("tur", "Turkish", "Latin", "ltr", True, True),
    "de": ("deu", "German", "Latin", "ltr", True, True),
    "es": ("spa", "Spanish", "Latin", "ltr", True, True),
    "ru": ("rus", "Russian", "Cyrillic", "ltr", True, True),
    "vi": ("vie", "Vietnamese", "Latin", "ltr", True, True),
}
SEED = "linuxboard-universal-eval-v1"


def download(code: str, cache: Path) -> Path:
    path = cache / f"{code}.tsv.bz2"
    if path.exists() and path.stat().st_size > 1000:
        return path
    cache.mkdir(parents=True, exist_ok=True)
    url = f"https://downloads.tatoeba.org/exports/per_language/{code}/{code}_sentences.tsv.bz2"
    print(f"downloading {url}", file=sys.stderr)
    with urllib.request.urlopen(url, timeout=120) as r, open(path, "wb") as f:
        f.write(r.read())
    return path


def read_sentences(path: Path, limit_lines: int = 400000):
    seen = set()
    out = []
    with bz2.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= limit_lines:
                break
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            text = parts[2].strip()
            if not text or len(text) > 220:
                continue
            # Skip sentences that are mostly symbols/duplicates.
            if text in seen:
                continue
            if sum(ch.isalpha() for ch in text) < 3:
                continue
            seen.add(text)
            out.append(text)
    return out


def main():
    cache = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/hermes/cache/scratch/tatoeba")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"source": "Tatoeba per-language sentence exports",
                "license": "CC BY 2.0 FR (https://tatoeba.org/en/terms_of_use)",
                "seed": SEED, "languages": {}}
    for lang, (code, name, script, direction, spaced, cased) in LANGS.items():
        sentences = read_sentences(download(code, cache))
        rng = random.Random(hashlib.sha256(f"{SEED}:{lang}".encode()).hexdigest())
        rng.shuffle(sentences)
        # Keep disjoint, reasonably sized split by whole sentences.
        train_target_chars = 180_000 if lang in ("en", "fr", "de", "es", "ru", "tr") else 110_000
        eval_target_chars = 26_000
        train, eval_ = [], []
        tc = ec = 0
        for s in sentences:
            if tc < train_target_chars:
                train.append(s)
                tc += len(s)
            elif ec < eval_target_chars:
                eval_.append(s)
                ec += len(s)
            else:
                break
        # Hard guarantee no sentence appears in both splits.
        eval_set = set(eval_)
        train = [s for s in train if s not in eval_set]
        (OUT / f"{lang}_train.txt").write_text("\n".join(train) + "\n", encoding="utf-8")
        (OUT / f"{lang}_eval.txt").write_text("\n".join(eval_) + "\n", encoding="utf-8")
        manifest["languages"][lang] = {
            "tatoeba_code": code, "name": name, "script": script, "direction": direction,
            "spaces_between_words": spaced, "has_case": cased,
            "train_sentences": len(train), "eval_sentences": len(eval_),
            "train_chars": tc, "eval_chars": ec,
            "train_sha256": hashlib.sha256((OUT / f"{lang}_train.txt").read_bytes()).hexdigest(),
            "eval_sha256": hashlib.sha256((OUT / f"{lang}_eval.txt").read_bytes()).hexdigest(),
        }
        print(f"{lang}: train {len(train)} sentences/{tc} chars; eval {len(eval_)}/{ec} chars")
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
