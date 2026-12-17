#!/usr/bin/env python3
"""Build the read-only base language models (English, French).

Sources: Project Gutenberg public-domain texts, OpenSubtitles-derived frequency
lists (hermitdave/FrequencyWords), and an authored conversational seed corpus.
Outputs compact SQLite databases with a word table and n-gram table.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gboard_linux.tokenizer import tokenize, deaccent_key, normalize_apostrophes, fold_key, compact_key, char_ngrams  # noqa: E402

RAW = ROOT / "data" / "raw"
OUT = ROOT / "gboard_linux" / "data"

BOOKS = {
    "en": ["pg1342.txt", "pg11.txt", "pg1661.txt", "pg2701.txt", "pg84.txt", "pg98.txt", "pg46.txt", "pg345.txt", "pg1260.txt", "pg158.txt"],
    "fr": ["pg17489.txt", "pg4650.txt", "pg14155.txt", "pg17990.txt", "pg5097.txt", "pg13951.txt"],
}
FREQ_FILES = {"en": "en_50k.txt", "fr": "fr_50k.txt"}
SEED_FILES = {"en": ROOT / "data" / "seed_en.txt", "fr": ROOT / "data" / "seed_fr.txt"}
WORD_OK = re.compile(r"^[^\W\d_]+(?:['\-][^\W\d_]+)*$", re.UNICODE)
MAX_WORD = 32
SEED_REPEAT = 20
PRIOR_SCALE = {"en": 290000.0, "fr": 240000.0}  # pseudo-count for the most frequent word


def strip_gutenberg(text: str) -> str:
    m = re.search(r"\*\*\* ?START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", text, re.I)
    if m:
        text = text[m.end():]
    m = re.search(r"\*\*\* ?END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK", text, re.I)
    if m:
        text = text[:m.start()]
    return text


def count_sentence(tokens, uni, caps, ngrams):
    words = [w for w, c in tokens]
    for w, c in tokens:
        uni[w] += 1
        if c:
            caps[w] += 1
    # sentence boundary markers: three <s> pads on the left, </s> at the end
    padded = ["<s>", "<s>", "<s>"] + words + ["</s>"]
    for i in range(3, len(padded)):
        w = padded[i]
        p1 = padded[i - 1]
        p2 = padded[i - 2]
        p3 = padded[i - 3]
        ngrams[(2, p1, w)] += 1
        ngrams[(3, p2 + " " + p1, w)] += 1
        ngrams[(4, p3 + " " + p2 + " " + p1, w)] += 1


def process_text(text: str, uni, caps, ngrams, sentences_counter=None):
    text = normalize_apostrophes(text).replace("\r", " ")
    # Paragraph blocks; process sentence by sentence with streaming regex.
    para_re = re.compile(r"\n\s*\n")
    for para in para_re.split(text):
        para = para.strip()
        if not para:
            continue
        para = re.sub(r"\s+", " ", para)
        pos = 0
        for m in re.finditer(r"[.!?…]+(?=[\"'»”’)\]]?(?:\s|$))", para):
            chunk = para[pos:m.end()]
            pos = m.end()
            toks = list(tokenize(chunk))
            if toks:
                count_sentence(toks, uni, caps, ngrams)
                if sentences_counter is not None:
                    sentences_counter[len(toks)] += 1
        tail = para[pos:]
        toks = list(tokenize(tail))
        if len(toks) >= 1:
            # trailing fragment still counts as a sentence for model purposes
            count_sentence(toks, uni, caps, ngrams)


def build_auxiliary_tables(con) -> dict:
    """Build generic, data-driven auxiliary indexes from the word table.

    * aliases: folded (diacritic-insensitive) and compact (punctuation-insensitive)
      lexicon keys for candidate generation in any language.
    * alphabet: character inventory with corpus weights.
    * char_ngrams: smoothed character 1/2/3-gram spelling model.
    """
    for t in ("aliases", "alphabet", "char_ngrams"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    con.execute("CREATE TABLE aliases(kind INTEGER NOT NULL, key TEXT NOT NULL, word TEXT NOT NULL, "
                "PRIMARY KEY(kind,key,word)) WITHOUT ROWID")
    con.execute("CREATE TABLE alphabet(ch TEXT PRIMARY KEY, weight REAL NOT NULL) WITHOUT ROWID")
    con.execute("CREATE TABLE char_ngrams(n INTEGER NOT NULL, ngram TEXT NOT NULL, count REAL NOT NULL, "
                "PRIMARY KEY(n,ngram)) WITHOUT ROWID")
    aliases = set()
    alpha = Counter()
    char_counts = Counter()
    for word, freq in con.execute("SELECT word, freq FROM words"):
        fk = fold_key(word)
        if fk != word:
            aliases.add((0, fk, word))
        ck = compact_key(word)
        if ck != word:
            aliases.add((1, ck, word))
        weight = min(4.0, 1.0 + math.log10(1.0 + max(0.0, float(freq))))
        for ch in word:
            if ch.isalpha():
                alpha[ch] += weight
        for n, gram in char_ngrams(word):
            char_counts[(n, gram)] += weight
    if aliases:
        con.executemany("INSERT INTO aliases(kind,key,word) VALUES(?,?,?)", sorted(aliases))
    # Keep the learned character inventory to Latin letters attested with
    # non-trivial corpus weight (drops stray Greek/Cyrillic/symbol noise while
    # preserving every accented Latin letter the data actually uses).
    if alpha:
        maxw = max(alpha.values())
        alpha = Counter({ch: wt for ch, wt in alpha.items()
                         if unicodedata.name(ch, "").startswith("LATIN") and wt >= maxw * 0.0003})
        con.executemany("INSERT INTO alphabet(ch,weight) VALUES(?,?)", alpha.items())
    if char_counts:
        con.executemany("INSERT INTO char_ngrams(n,ngram,count) VALUES(?,?,?)",
                        [(n, gram, float(c)) for (n, gram), c in char_counts.items()])
    return {"aliases": len(aliases), "alphabet": len(alpha), "char_ngrams": len(char_counts)}


def load_freq(lang, prior):
    path = RAW / FREQ_FILES[lang]
    entries = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rsplit(" ", 1)
            if len(parts) != 2:
                continue
            w = parts[0].strip().lower()
            try:
                c = int(parts[1])
            except ValueError:
                continue
            if not WORD_OK.match(w) or len(w) > MAX_WORD:
                continue
            entries.append((w, c))
    if not entries:
        return
    top = entries[0][1]
    scale = PRIOR_SCALE[lang] / max(1, top)
    for w, c in entries[:40000]:
        prior[w] = prior.get(w, 0.0) + c * scale


def build(lang: str):
    t0 = time.time()
    uni = Counter()
    caps = Counter()
    ngrams = Counter()
    # --- Gutenberg books ---
    for fn in BOOKS[lang]:
        p = RAW / fn
        if not p.exists():
            print("  missing", p)
            continue
        raw = p.read_text(encoding="utf-8", errors="replace")
        process_text(strip_gutenberg(raw), uni, caps, ngrams)
        print(f"  {fn}: {len(raw)/1e6:.2f} MB")
    # --- frequency prior for unigrams (kept separate from corpus counts) ---
    prior = Counter()
    load_freq(lang, prior)
    # --- seed conversational corpus (repeated for weight) ---
    seed_text = SEED_FILES[lang].read_text(encoding="utf-8")
    for _ in range(SEED_REPEAT):
        process_text(seed_text, uni, caps, ngrams)
    # Corpus counts include books and the seed corpus, but not the frequency prior.
    corpus_uni = Counter(uni)
    for w, c in prior.items():
        uni[w] += c
    # --- prune ---
    thresholds = {2: 3, 3: 3, 4: 3}
    kept = Counter({k: v for k, v in ngrams.items() if v >= thresholds[k[0]]})
    # Filter words: must match pattern, length limit; keep corpus or freq words
    words = {}
    for w, c in uni.items():
        if not WORD_OK.match(w) or len(w) > MAX_WORD:
            continue
        if c <= 0:
            continue
        corpus_count = corpus_uni.get(w, 0)
        cap_count = caps.get(w, 0)
        words[w] = (float(c), float(cap_count), int(corpus_count))
    # Need every ngram word/context token to exist in words (synthetic markers excluded)
    out = OUT / f"base_{lang}.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".db.tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA page_size=4096")
    con.execute("CREATE TABLE words(word TEXT PRIMARY KEY, freq REAL NOT NULL, caps REAL NOT NULL, corpus INTEGER NOT NULL) WITHOUT ROWID")
    con.execute("CREATE TABLE ngrams(ord INTEGER NOT NULL, ctx TEXT NOT NULL, word TEXT NOT NULL, count REAL NOT NULL, PRIMARY KEY(ord, ctx, word)) WITHOUT ROWID")
    con.executemany("INSERT INTO words(word,freq,caps,corpus) VALUES(?,?,?,?)",
                    [(w, v[0], v[1], v[2]) for w, v in words.items()])
    con.executemany("INSERT INTO ngrams(ord,ctx,word,count) VALUES(?,?,?,?)",
                    [(k[0], k[1], k[2], float(v)) for k, v in kept.items()])
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    aux = build_auxiliary_tables(con)
    con.executemany("INSERT INTO meta(key,value) VALUES(?,?)", [
        ("lang", lang), ("built", time.strftime("%Y-%m-%d")),
        ("words", str(len(words))), ("ngrams", str(len(kept))),
        ("aliases", str(aux["aliases"])), ("alphabet", str(aux["alphabet"])),
        ("char_ngrams", str(aux["char_ngrams"])),
        ("thresholds", "2:3,3:3,4:3"), ("sources", "Project Gutenberg; hermitdave/FrequencyWords; curated seed corpus"),
    ])
    con.commit()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, out)
    print(f"[{lang}] words={len(words)} ngrams={len(kept)} size={out.stat().st_size/1e6:.1f} MB time={time.time()-t0:.1f}s")
    # sanity predictions
    con = sqlite3.connect(out)
    for ctx in (["i", "would", "like", "to"] if lang == "en" else ["je", "voudrais"]):
        c = " ".join(ctx[-3:])
        rows = con.execute("SELECT word, count FROM ngrams WHERE ord=? AND ctx=? ORDER BY count DESC LIMIT 5", (len(ctx) + 1 if len(ctx) < 3 else 4, c)).fetchall()
        print("  ctx", c, "->", rows)
    con.close()


def char_only(lang: str):
    out = OUT / f"base_{lang}.db"
    con = sqlite3.connect(out)
    aux = build_auxiliary_tables(con)
    for k, v in aux.items():
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (k, str(v)))
    con.commit()
    con.execute("VACUUM")
    con.close()
    print(f"[{lang}] auxiliary tables rebuilt: {aux} size={out.stat().st_size/1e6:.1f} MB")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--char-only":
        for lang in (args[1:] or ["en", "fr"]):
            char_only(lang)
    else:
        for lang in (args or ["en", "fr"]):
            build(lang)
