from __future__ import annotations

import codecs
import re
import time
from pathlib import Path
from typing import Callable

from .config import normalize_lang_code
from .store import PersonalStore, finalize_payload
from .tokenizer import (SENTENCE_END, normalize_text, tokenize, detect_continuous,
                        graphemes, is_letter, is_mark, is_cased, CONNECTORS)

CHUNK_BYTES = 64 * 1024
SENT_SPLIT_RE = re.compile(r"([.!?…؟۔।॥。！？]+|\n+)")
NGRAM_BATCH_LIMITS = {2: 16384, 3: 8192, 4: 6144}
ASSOC_BATCH_LIMIT = 8192
_HORIZONTAL_SPACE = set(" \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000")



def _pending_token_length(text: str, mode: str) -> int:
    if not text:
        return 0
    window_length = min(256, len(text))

    def word_unit(unit: str) -> bool:
        first_character = unit[0]
        return is_mark(first_character) or (is_letter(first_character)
               and (mode != "continuous" or is_cased(first_character)))

    while True:
        units = graphemes(text[-window_length:])
        last_unit = units[-1]
        if mode == "continuous" and is_letter(last_unit[0]) and not is_cased(last_unit[0]):
            if len(last_unit) < window_length or window_length == len(text):
                return len(last_unit)
        else:
            index = len(units) - 1
            if last_unit[0] in CONNECTORS:
                index -= 1
            if index < 0 or not word_unit(units[index]):
                return 0
            while index >= 0:
                if word_unit(units[index]):
                    index -= 1
                elif (units[index][0] in CONNECTORS and index > 0 and word_unit(units[index - 1])):
                    index -= 1
                else:
                    break
            if index >= 0 or window_length == len(text):
                return sum(len(unit) for unit in units[index + 1:])
        window_length = min(len(text), window_length * 2)


def _split_pending_text(text: str, mode: str) -> tuple[str, str]:
    pending_length = _pending_token_length(text, mode)
    if not pending_length:
        return text, ""
    pending_text = text[-pending_length:]
    complete_text = text[:-pending_length]
    if len(pending_text) > 80:
        trailing_connector = pending_text[-1] if pending_text[-1] in CONNECTORS else ""
        pending_text = pending_text[:80].rstrip(CONNECTORS) + trailing_connector
    return complete_text, pending_text

def _profile_sample(text: str) -> dict[str, int]:
    if text.isascii():
        letters = sum(1 for c in text if ("a" <= c <= "z") or ("A" <= c <= "Z"))
        cased = letters
    else:
        letters = cased = 0
        for c in text:
            if c.isascii():
                if ("a" <= c <= "z") or ("A" <= c <= "Z"):
                    letters += 1
                    cased += 1
            elif c.isalpha():
                letters += 1
                if c.lower() != c.upper():
                    cased += 1
    spaces = sum(1 for ch in text if ch in _HORIZONTAL_SPACE)
    chunks = [c for c in re.split(r"\s+", text) if any(ch.isalpha() for ch in c)]
    long_chunks = 0
    for c in chunks:
        if c.isascii():
            if len(c) >= 8:
                long_chunks += 1
            continue
        cg = graphemes(c)
        if sum(1 for g in cg if g and is_letter(g[0])) >= 8:
            long_chunks += 1
    return {"letter_chars": letters, "cased_chars": cased, "space_chars": spaces,
            "chunks": len(chunks), "long_chunks": long_chunks}


class ImportCancelled(Exception):
    pass


class _ImportBuilder:
    def __init__(self, batch_tokens: int = 20000, mode: str | None = None):
        self.batch_tokens = batch_tokens
        self.mode = mode
        self.payload: dict = {"w": {}, "n": {}, "a": {}, "s": {}, "k": {}}
        self.tokens_in_batch = 0
        self.total_tokens = 0
        self.total_words = 0
        self.total_ngrams = 0
        self.last3 = ["<s>", "<s>", "<s>"]
        self.sent_len = 0
        self.pending_gap = ""
        self.in_sentence = False

    def _w(self, word: str, delta: int = 1):
        w = self.payload["w"]
        w[word] = w.get(word, 0) + delta

    def _n(self, ord_: int, ctx: str, word: str):
        n = self.payload["n"]
        key = (ord_, ctx, word)
        n[key] = n.get(key, 0) + 1

    def _a(self, a: str, b: str):
        a_d = self.payload["a"]
        key = (a, b)
        a_d[key] = a_d.get(key, 0) + 1

    def _s(self, key: str, delta: int = 1):
        s = self.payload["s"]
        s[key] = s.get(key, 0) + delta

    def _end_sentence(self, ending_punct: str = "") -> None:
        if not self.in_sentence or self.sent_len == 0:
            self.in_sentence = False
            self.sent_len = 0
            self.last3 = ["<s>", "<s>", "<s>"]
            return
        p1, p2, p3 = self.last3[-1], self.last3[-2], self.last3[-3]
        self._n(2, p1, "</s>")
        self._n(3, p2 + " " + p1, "</s>")
        self._n(4, p3 + " " + p2 + " " + p1, "</s>")
        self._s("sentences")
        self._s("sentence_words", self.sent_len)
        if ending_punct and any(c in SENTENCE_END for c in ending_punct):
            self._s("periods")
            if "?" in ending_punct:
                self._s("questions")
            if "!" in ending_punct:
                self._s("exclamations")
        self.sent_len = 0
        self.in_sentence = False
        self.last3 = ["<s>", "<s>", "<s>"]

    def feed_token(self, raw_word: str, capitalized: bool) -> None:
        w = raw_word.lower()
        if len(w) > 64:
            return
        if not self.in_sentence:
            self.in_sentence = True
            self.sent_len = 0
            self.last3 = ["<s>", "<s>", "<s>"]
        self.total_tokens += 1
        self.tokens_in_batch += 1
        self.sent_len += 1
        payload = self.payload
        wd = payload["w"]
        wd[w] = wd.get(w, 0) + 1
        nd = payload["n"]
        last3 = self.last3
        p1 = last3[2]
        p2 = last3[1]
        p3 = last3[0]
        key = (2, p1, w)
        nd[key] = nd.get(key, 0) + 1
        key = (3, p2 + " " + p1, w)
        nd[key] = nd.get(key, 0) + 1
        key = (4, p3 + " " + p2 + " " + p1, w)
        nd[key] = nd.get(key, 0) + 1
        if p2 != "<s>":
            ad = payload["a"]
            key = (p2, w)
            ad[key] = ad.get(key, 0) + 1
        sd = payload["s"]
        sd["words"] = sd.get("words", 0) + 1
        if capitalized:
            sd["capitalized_words"] = sd.get("capitalized_words", 0) + 1
        kd = payload["k"]
        pair = kd.get(w)
        if pair is None:
            kd[w] = [1 if capitalized else 0, 1]
        else:
            pair[0] += 1 if capitalized else 0
            pair[1] += 1
        last3[0] = p2
        last3[1] = p1
        last3[2] = w

    def feed_text(self, text: str) -> None:
        text = normalize_text(text)
        if not text:
            return
        if self.mode is None:
            self.mode = "continuous" if detect_continuous(text) else "word"
        prof = _profile_sample(text)
        sd = self.payload["s"]
        for k, v in prof.items():
            sd[k] = sd.get(k, 0) + v
        for part in SENT_SPLIT_RE.split(text):
            if not part:
                continue
            if SENT_SPLIT_RE.fullmatch(part):
                if self.in_sentence:
                    self._end_sentence(part)
                continue
            for tok, cap in tokenize(part, mode=self.mode):
                self.feed_token(tok, cap)

    def finish(self) -> None:
        if self.in_sentence:
            self._end_sentence(self.pending_gap)
        self.pending_gap = ""

    def _retain_informative_counts(self, items, maximum_entries: int):
        if len(items) <= maximum_entries:
            return items
        context_totals = {}
        for key, count in items:
            context = key[-2]
            context_totals[context] = context_totals.get(context, 0) + count
        marginal_counts = self.payload["w"]
        sentence_count = self.payload["s"].get("sentences", 0)

        def evidence_rank(item):
            key, count = item
            context, word = key[-2:]
            marginal_count = sentence_count if word == "</s>" else marginal_counts.get(word, 0)
            relative_information = count / (context_totals[context] * max(1, marginal_count))
            return -count, -relative_information, key

        return sorted(items, key=evidence_rank)[:maximum_entries]

    def _prune_rare_contexts(self) -> None:
        nd = self.payload["n"]
        if nd:
            by_order: dict[int, list[tuple[tuple, int]]] = {}
            for key, count in nd.items():
                by_order.setdefault(key[0], []).append((key, count))
            kept_n: dict = {}
            for order, items in by_order.items():
                limit = NGRAM_BATCH_LIMITS.get(order, 384)
                for key, count in self._retain_informative_counts(items, limit):
                    kept_n[key] = count
            self.payload["n"] = kept_n
        ad = self.payload["a"]
        if len(ad) > ASSOC_BATCH_LIMIT:
            self.payload["a"] = dict(self._retain_informative_counts(list(ad.items()), ASSOC_BATCH_LIMIT))

    def pop_batch(self) -> tuple[dict, int]:
        self._prune_rare_contexts()
        payload = finalize_payload(self.payload)
        toks = self.tokens_in_batch
        self.total_words += len(payload.get("w", {}))
        self.total_ngrams += len(payload.get("n", []))
        self.payload = {"w": {}, "n": {}, "a": {}, "s": {}, "k": {}}
        self.tokens_in_batch = 0
        return payload, toks


def import_text_file(path: str | Path, lang: str, store: PersonalStore | None = None,
                     progress: Callable[[dict], None] | None = None,
                     cancel_event=None, batch_tokens: int = 16000,
                     dataset_name: str | None = None,
                     timestamp: int | None = None) -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    raw_language_code = (lang or "").strip().lower()
    lang = normalize_lang_code(raw_language_code)
    if not lang or len(lang) > 32:
        raise ValueError(f"invalid language code: {raw_language_code!r}")
    own_store = store is None
    store = store or PersonalStore()
    store.ensure_language(lang)
    total_bytes = path.stat().st_size
    name = dataset_name or path.name
    st_existing = store.style_counts(lang)
    meta = store.language_meta(lang)
    initial_mode = None
    if int(meta.get("continuous", -1)) in (0, 1) or st_existing.get("chunks", 0) >= 15:
        initial_mode = store.language_mode(lang)
    dataset_id = store.create_dataset(name, str(path.resolve()), lang)
    builder = _ImportBuilder(batch_tokens=batch_tokens, mode=initial_mode)
    ts0 = int(time.time() if timestamp is None else timestamp)
    try:
        _row = store.con.execute("PRAGMA cache_size").fetchone()
        orig_cache_size = int(_row[0]) if _row else -8000
    except Exception:
        orig_cache_size = -8000
    try:
        store.con.execute("PRAGMA cache_size=-32768")
    except Exception:
        pass
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    bytes_read = 0
    batches = 0
    t0 = time.time()
    carry = ""
    try:
        with open(path, "rb") as f:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise ImportCancelled()
                raw = f.read(CHUNK_BYTES)
                if not raw:
                    break
                bytes_read += len(raw)
                text = normalize_text(carry + decoder.decode(raw))
                if builder.mode is None and text:
                    builder.mode = "continuous" if detect_continuous(text) else "word"
                text, carry = _split_pending_text(text, builder.mode or "word")
                if text:
                    builder.feed_text(text)
                if builder.tokens_in_batch >= batch_tokens:
                    payload, _toks = builder.pop_batch()
                    store.record_event(lang, "import", payload, ts=ts0, dataset_id=dataset_id)
                    batches += 1
                    if progress:
                        progress({"bytes": bytes_read, "total": total_bytes, "tokens": builder.total_tokens,
                                  "batch": batches, "stage": "importing", "dataset": name})
                    if cancel_event is not None and cancel_event.is_set():
                        raise ImportCancelled()
        tail = decoder.decode(b"", final=True)
        if carry + tail:
            builder.feed_text(carry + tail)
        builder.finish()
        if builder.tokens_in_batch > 0:
            payload, _toks = builder.pop_batch()
            store.record_event(lang, "import", payload, ts=ts0, dataset_id=dataset_id)
            batches += 1
        if cancel_event is not None and cancel_event.is_set():
            raise ImportCancelled()
        store.finish_dataset(dataset_id, bytes_read, builder.total_tokens,
                             builder.total_words, builder.total_ngrams, status="done")
        if progress:
            progress({"bytes": total_bytes, "total": total_bytes, "tokens": builder.total_tokens,
                      "batch": batches, "stage": "done", "dataset": name})
        return {
            "dataset_id": dataset_id, "name": name, "lang": lang, "bytes": bytes_read,
            "tokens": builder.total_tokens, "batches": batches,
            "seconds": round(time.time() - t0, 2),
            "tokens_per_second": int(builder.total_tokens / max(0.001, time.time() - t0)),
        }
    except ImportCancelled:
        try:
            store.remove_dataset(dataset_id, progress=None)
        except Exception:
            pass
        raise
    except Exception:
        try:
            store.remove_dataset(dataset_id, progress=None)
        except Exception:
            pass
        raise
    finally:
        try:
            store.con.execute(f"PRAGMA cache_size={int(orig_cache_size)}")
        except Exception:
            pass
        if own_store:
            store.close()
