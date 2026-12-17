#!/usr/bin/env python3
"""Prepare independent held-out evaluation corpora (not used by base models).

Sources (Project Gutenberg public domain, IDs not present in data/raw/BOOKS):
  en pg1228 On the Origin of Species (science prose; train/eval split)
  en pg1400 Great Expectations (unseen fiction, evaluation only)
  fr pg800  Le tour du monde en quatre-vingts jours (train/eval split)

The raw downloads are fetched only if absent; the processed compact fixtures
are committed under audit/data/ so evaluation and tests run fully offline.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "audit" / "data"
CACHE = Path("/tmp/gbeval")
SOURCES = {
    "1228": "https://www.gutenberg.org/cache/epub/1228/pg1228.txt",
    "1400": "https://www.gutenberg.org/cache/epub/1400/pg1400.txt",
    "800": "https://www.gutenberg.org/cache/epub/800/pg800.txt",
}
START = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.I | re.S)
END = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK", re.I)


def fetch(pid: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"pg{pid}.txt"
    if not p.exists():
        subprocess.run(["curl", "-L", "--max-time", "40", "-sS", "-o", str(p), SOURCES[pid]], check=True)
    raw = p.read_text(encoding="utf-8", errors="replace")
    m = START.search(raw)
    if m:
        raw = raw[m.end():]
    m = END.search(raw)
    if m:
        raw = raw[:m.start()]
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    return raw


def clean_paragraphs(text: str, min_words: int = 5) -> list[str]:
    text = text.replace("\u00ad", "")
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        block = re.sub(r"[ \t]+", " ", block)
        block = re.sub(r"\s*\n\s*", " ", block).strip()
        words = re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", block)
        if len(words) < min_words:
            continue
        # Keep sentences bounded so evaluation slices are predictable and clean.
        for sent in re.split(r"(?<=[.!?…])\s+", block):
            sw = re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", sent)
            if len(sw) >= 5:
                out.append(sent.strip())
    return out


def take_slice(items: list[str], start_frac: float, end_frac: float, target_chars: int) -> str:
    a = int(len(items) * start_frac)
    b = int(len(items) * end_frac)
    picked: list[str] = []
    n = 0
    for s in items[a:b]:
        if n >= target_chars:
            break
        picked.append(s)
        n += len(s) + 1
    return "\n".join(picked) + "\n"


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    origin = clean_paragraphs(fetch("1228"))
    expect = clean_paragraphs(fetch("1400"))
    tour = clean_paragraphs(fetch("800"))
    files = {
        "en_train_origin.txt": take_slice(origin, 0.02, 0.42, 130_000),
        "en_eval_origin.txt": take_slice(origin, 0.80, 0.98, 70_000),
        "en_eval_expectations.txt": take_slice(expect, 0.55, 0.90, 70_000),
        "fr_train_tour.txt": take_slice(tour, 0.02, 0.40, 110_000),
        "fr_eval_tour.txt": take_slice(tour, 0.80, 0.98, 60_000),
    }
    for name, text in files.items():
        p = DATA / name
        p.write_text(text, encoding="utf-8")
        print(f"{name}: {len(text):,} chars, {len(text.splitlines())} sentences")


if __name__ == "__main__":
    main()
