"""Text normalisation and tokenisation shared by import, learning and models."""
from __future__ import annotations

import re
import unicodedata

APOSTROPHES = "'’‘`´"
# A word: letters (incl. accented), optionally joined by apostrophes or hyphens.
WORD_RE = re.compile(
    r"[^\W\d_]+(?:[%s\-][^\W\d_]+)*" % APOSTROPHES,
    re.UNICODE,
)
SENTENCE_END = ".!?…"
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
_PUNCT_MAP = {ord("’"): "'", ord("‘"): "'", ord("`"): "'", ord("´"): "'"}


def normalize_apostrophes(text: str) -> str:
    return text.translate(_PUNCT_MAP)


def normalize_word(word: str) -> str:
    return normalize_apostrophes(word).lower()


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def deaccent_key(word: str) -> str:
    """Lower-case, accent-free key used for accent-insensitive lookup."""
    return strip_accents(normalize_word(word))


def tokenize(text: str):
    """Yield (normalised_word, was_capitalised) tuples from arbitrary text."""
    for m in WORD_RE.finditer(normalize_apostrophes(text)):
        raw = m.group(0)
        w = raw.lower()
        if len(w) > 40:
            continue
        yield w, raw[0].isupper()


def iter_sentences(text: str):
    """Split a paragraph/block into sentences, yielding lists of tokens.

    Token items are (word, capitalised).  Sentence punctuation is treated as a
    boundary.  This is intentionally simple and fast; it is used for statistics
    and for n-gram boundary markers, not for grammatical analysis.
    """
    pos = 0
    for m in re.finditer(r"[.!?…]+(?=\s|$)", text):
        chunk = text[pos:m.end()]
        pos = m.end()
        toks = list(tokenize(chunk))
        if toks:
            yield toks
    tail = text[pos:]
    if tail:
        toks = list(tokenize(tail))
        if toks:
            yield toks


def split_words_prefix(text: str, max_words: int = 4):
    """Return the last ``max_words`` words before the cursor in ``text``.

    The surrounding-text API gives everything before the caret, possibly in the
    middle of a word.  The trailing partial word (if any) is dropped when the
    text does not end in whitespace; the engine supplies the in-progress word
    separately.  Returns (words, ends_with_space, trailing_fragment).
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


def is_word_char(ch: str) -> bool:
    return bool(ch) and (ch.isalpha() or ch.isdigit() or ch in APOSTROPHES or ch == "-")


def looks_sensitive(settings_or_purpose=None) -> bool:  # placeholder kept for adapters
    return False
