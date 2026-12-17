from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

APOSTROPHES = "'’‘`´ʼ"
HYPHENS = "-‐‑"
CONNECTORS = APOSTROPHES + HYPHENS
_PUNCT_MAP = {ord(c): "'" for c in APOSTROPHES if c != "'"}
_PUNCT_MAP.update({ord(c): "-" for c in HYPHENS if c != "-"})
SENTENCE_END = ".!?…؟۔।॥。！？"
BOUNDARY_PUNCT = set(",.;:!?)]}\\\"'…،؛؟۔।॥。！？；：、）】」』》〉”’")
OPENING_PUNCT = set("\"'([{‘“«¡¿（【「『《〈")
CLOSING_PUNCT = set("\"')]}’”»）】」』》〉")

WORD_RE = re.compile(
    r"[^\W\d_](?:[^\W\d_]|[%s])*" % re.escape(CONNECTORS), re.UNICODE)
_PARTIAL_RE = re.compile(r"[^\W\d_](?:[^\W\d_]|[%s])*$" % re.escape(CONNECTORS), re.UNICODE)

_VARIATION = {0xFE00, 0xFE0F, 0xE0100, 0xE01EF}
_ZWJ = "\u200d"
_VIrama_NAME = "VIRAMA"


def normalize_apostrophes(text: str) -> str:
    if text.isascii():
        return text
    return text.translate(_PUNCT_MAP)


def normalize_text(text: str) -> str:
    if text.isascii():
        return text
    text = unicodedata.normalize("NFC", text)
    return normalize_apostrophes(text)


def normalize_word(word: str) -> str:
    if word.isascii():
        return word.lower()
    return normalize_text(word).lower()


def strip_accents(text: str) -> str:
    if text.isascii():
        return text
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def deaccent_key(word: str) -> str:
    return fold_key(word)


@lru_cache(maxsize=131072)
def fold_key(word: str) -> str:
    return strip_accents(normalize_word(word))


@lru_cache(maxsize=131072)
def compact_key(word: str) -> str:
    folded = fold_key(word)
    for ch in CONNECTORS:
        if ch in folded:
            folded = folded.replace(ch, "")
    return folded


def _is_regional(ch: str) -> bool:
    o = ord(ch)
    return 0x1F1E6 <= o <= 0x1F1FF


def _ends_virama(cluster: str) -> bool:
    if not cluster:
        return False
    last = cluster[-1]
    if unicodedata.category(last) != "Mn":
        return False
    try:
        return _VIrama_NAME in unicodedata.name(last)
    except ValueError:
        return False


def graphemes(text: str) -> list[str]:
    if not text:
        return []
    if text.isascii():
        return list(text)
    text = unicodedata.normalize("NFC", text)
    out: list[str] = []
    for ch in text:
        if not out:
            out.append(ch)
            continue
        cat = unicodedata.category(ch)
        prev = out[-1]
        cp = ord(ch)
        if cat in ("Mn", "Mc", "Me", "Cf", "Sk") or cp in _VARIATION or ch == _ZWJ or prev.endswith(_ZWJ):
            out[-1] = prev + ch
        elif _is_regional(ch) and len(prev) == 1 and _is_regional(prev):
            out[-1] = prev + ch
        elif _ends_virama(prev) and cat.startswith("L"):
            out[-1] = prev + ch
        else:
            out.append(ch)
    return out


def is_mark(ch: str) -> bool:
    if not ch:
        return False
    c = ch[0]
    if c.isascii():
        return False
    return unicodedata.category(c).startswith("M")


def is_letter(ch: str) -> bool:
    if not ch:
        return False
    c = ch[0]
    if c.isascii():
        return ("a" <= c <= "z") or ("A" <= c <= "Z")
    return unicodedata.category(c).startswith("L")


def is_cased(ch: str) -> bool:
    if not ch:
        return False
    c = ch[0]
    if c.isascii():
        return ("a" <= c <= "z") or ("A" <= c <= "Z")
    return c.lower() != c.upper()


def is_connector(ch: str) -> bool:
    return bool(ch) and ch[0] in CONNECTORS


def is_digit(ch: str) -> bool:
    if not ch:
        return False
    c = ch[0]
    if c.isascii():
        return "0" <= c <= "9"
    return c.isdigit()


def _yield_word_mode(gs: list[str]):
    i, n = 0, len(gs)
    while i < n:
        g = gs[i]
        if not g or not is_letter(g[0]):
            i += 1
            continue
        buf = g
        cap = g[0].isupper()
        i += 1
        while i < n:
            ng = gs[i]
            if not ng:
                break
            nb = ng[0]
            if is_letter(nb) or is_mark(nb):
                buf += ng
                i += 1
            elif nb in CONNECTORS and i + 1 < n and gs[i + 1] and is_letter(gs[i + 1][0]):
                buf += ng
                i += 1
            else:
                break
        yield normalize_word(buf), cap


def _yield_continuous_mode(gs: list[str]):
    i, n = 0, len(gs)
    while i < n:
        g = gs[i]
        if not g or not is_letter(g[0]):
            i += 1
            continue
        base = g[0]
        if is_cased(base):
            buf = g
            cap = base.isupper()
            i += 1
            while i < n:
                ng = gs[i]
                if not ng:
                    break
                nb = ng[0]
                if (is_letter(nb) and is_cased(nb)) or is_mark(nb):
                    buf += ng
                    i += 1
                elif nb in CONNECTORS and i + 1 < n and gs[i + 1] and is_cased(gs[i + 1][0]):
                    buf += ng
                    i += 1
                else:
                    break
            yield normalize_word(buf), cap
        else:
            yield normalize_word(g), base.isupper()
            i += 1


_ASCII_WORD_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['\-][A-Za-z]+)*")
_ASCII_TRAIL_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['\-][A-Za-z]+)*$")


def tokenize(text: str, mode: str = "word"):
    text = normalize_text(text)
    if mode == "word" and text.isascii():
        for m in _ASCII_WORD_TOKEN_RE.finditer(text):
            w = m.group(0)
            if len(w) <= 64:
                yield w.lower(), ("a" <= w[0] <= "z") is False and ("A" <= w[0] <= "Z")
        return
    gs = graphemes(text)
    it = _yield_continuous_mode(gs) if mode == "continuous" else _yield_word_mode(gs)
    for unit, cap in it:
        if len(unit) > 64:
            continue
        yield unit, cap


def split_words_prefix(text: str, max_words: int = 4, mode: str = "word"):
    text = normalize_text(text)
    ends_space = bool(text) and text[-1].isspace()
    if not ends_space:
        gs = graphemes(text)
        if gs and is_letter(gs[-1][0]):
            if mode == "continuous" and not is_cased(gs[-1][0]):
                pass
            else:
                m = _PARTIAL_RE.search(text)
                if m and m.group(0):
                    frag = m.group(0)
                    frag_gs = graphemes(frag)
                    if frag_gs and is_letter(frag_gs[0][0]) and is_cased(frag_gs[0][0]):
                        text = text[: m.start()]
        else:
            ends_space = True
    words = [w for w, _ in tokenize(text, mode=mode)]
    return words[-max_words:], ends_space


def char_ngrams(word: str):
    gs = graphemes(normalize_word(word))
    padded = ["^", "^"] + gs + ["$", "$"]
    for i, ch in enumerate(padded):
        yield 1, ch
        if i >= 1:
            yield 2, padded[i - 1] + ch
        if i >= 2:
            yield 3, padded[i - 2] + padded[i - 1] + ch


def trailing_token_len(text: str, mode: str = "word") -> int:
    if not text:
        return 0
    if text.isascii() and mode != "continuous":
        m = _ASCII_TRAIL_TOKEN_RE.search(text)
        return len(m.group(0)) if m else 0
    tail = text[-256:]
    gs = graphemes(tail)
    if not gs:
        return 0
    if mode == "continuous" and is_letter(gs[-1][0]) and not is_cased(gs[-1][0]):
        return len(gs[-1])
    idx = len(gs) - 1
    length = 0
    saw_letter = False
    while idx >= 0:
        g = gs[idx]
        if not g:
            break
        b = g[0]
        if is_letter(b) or is_mark(b):
            saw_letter = True
            length += len(g)
            idx -= 1
        elif b in CONNECTORS and saw_letter and idx > 0 and gs[idx - 1] and is_letter(gs[idx - 1][0]):
            length += len(g)
            idx -= 1
        else:
            break
    return length if saw_letter else 0


def last_token(text: str, mode: str = "word") -> str:
    n = trailing_token_len(text, mode)
    return text[len(text) - n:] if n else ""


def detect_continuous(text: str) -> bool:
    sample = text[:120000]
    if not sample.strip():
        return False
    gs = graphemes(sample)
    letters = sum(1 for g in gs if g and is_letter(g[0]))
    spaces = sum(1 for ch in sample if ch in " \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000")
    chunks = [c for c in re.split(r"\s+", sample) if any(ch.isalpha() for ch in c)]
    cased = sum(1 for g in gs if g and is_letter(g[0]) and is_cased(g[0]))
    if len(chunks) < 15 or letters < 200:
        if letters < 10:
            return False
        if cased == 0 and spaces == 0:
            return True
        if cased == 0 and spaces / max(1, letters) < 0.05:
            avg = letters / max(1, len(chunks))
            return avg >= 5.0
        return False
    long_chunks = 0
    for c in chunks:
        cg = graphemes(c)
        if sum(1 for g in cg if g and is_letter(g[0])) >= 8:
            long_chunks += 1
    return (long_chunks / len(chunks) >= 0.45) and (spaces / max(1, letters) < 0.08)
