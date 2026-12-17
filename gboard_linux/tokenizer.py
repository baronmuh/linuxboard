"""Text normalisation and tokenisation shared by import, learning and models."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

APOSTROPHES = "'’‘`´"
# A word: letters (incl. accented), optionally joined by apostrophes or hyphens.
WORD_RE = re.compile(
    r"[^\W\d_]+(?:[%s\-][^\W\d_]+)*" % APOSTROPHES,
    re.UNICODE,
)
SENTENCE_END = ".!?…"
_PUNCT_MAP = {ord("’"): "'", ord("‘"): "'", ord("`"): "'", ord("´"): "'"}


def normalize_apostrophes(text: str) -> str:
    if text.isascii():
        return text
    return text.translate(_PUNCT_MAP)


def normalize_word(word: str) -> str:
    if word.isascii():
        return word.lower()
    return normalize_apostrophes(word).lower()


def strip_accents(text: str) -> str:
    if text.isascii():
        return text
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def deaccent_key(word: str) -> str:
    """Lower-case, accent-free key used for accent-insensitive lookup."""
    return fold_key(word)


@lru_cache(maxsize=131072)
def fold_key(word: str) -> str:
    """Generic diacritic-insensitive key (Unicode decomposition, any language)."""
    return strip_accents(normalize_word(word))


@lru_cache(maxsize=131072)
def compact_key(word: str) -> str:
    """Diacritic- and apostrophe/hyphen-insensitive key for spelling variants."""
    return fold_key(word).replace("'", "").replace("-", "")


def char_ngrams(word: str):
    """Yield (n, ngram) character n-grams of a boundary-padded word.

    Boundary markers let the statistical spelling model learn prefixes/suffixes
    and word-shape preferences from a lexicon without language-specific rules.
    """
    padded = "^^" + normalize_word(word) + "$$"
    for i, ch in enumerate(padded):
        yield 1, ch
        if i >= 1:
            yield 2, padded[i - 1:i + 1]
        if i >= 2:
            yield 3, padded[i - 2:i + 1]


def tokenize(text: str):
    """Yield (normalised_word, was_capitalised) tuples from arbitrary text."""
    for m in WORD_RE.finditer(normalize_apostrophes(text)):
        raw = m.group(0)
        w = raw.lower()
        if len(w) > 40:
            continue
        yield w, raw[0].isupper()


def split_words_prefix(text: str, max_words: int = 4):
    """Return (last words before the cursor, ends_with_space).

    The surrounding-text API gives everything before the caret, possibly in the
    middle of a word.  The trailing partial word (if any) is dropped when the
    text does not end in whitespace; the engine supplies the in-progress word
    separately.
    """
    text = normalize_apostrophes(text)
    ends_space = bool(text) and text[-1].isspace()
    if not ends_space:
        # Drop the fragment after the last whitespace/punctuation boundary.
        m = re.search(r"[^\W\d_][\w'’\-]*$", text, re.UNICODE)
        # Only drop it if it looks like a word being typed (letters only).
        if m and m.group(0):
            frag = m.group(0)
            # punctuation such as a period is not part of the fragment
            if re.fullmatch(r"[^\W\d_][^\W\d_\-']*", frag, re.UNICODE):
                text = text[: m.start()]
        else:
            ends_space = True
    words = [w for w, _ in tokenize(text)]
    return words[-max_words:], ends_space
