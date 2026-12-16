"""Streaming, incremental import of large plain-text training datasets.

The importer never loads the file in memory: it decodes fixed-size chunks,
tokenises incrementally, keeps a bounded n-gram batch in memory and flushes
aggregated deltas into the personal model every ``batch_tokens`` tokens.  The
engine keeps answering keystrokes while this runs in a background thread; WAL
mode lets readers continue without blocking.
"""
from __future__ import annotations

import codecs
import re
import time
from pathlib import Path
from typing import Callable

from .store import PersonalStore, finalize_payload
from .tokenizer import SENTENCE_END, normalize_apostrophes, WORD_RE

CHUNK_BYTES = 64 * 1024  # 64 KiB decoded incrementally, keeping memory bounded
SENT_END_RE = re.compile(r"[.!?…]")
PARTIAL_WORD_RE = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]*)?$")
# High-diversity text can contain one unique n-gram per token.  Persisting every
# rare one-off context explodes the database and makes rollback slow, so each
# batch keeps the most frequent n-grams per order plus the strongest skip-gram
# associations.  All word frequencies, and all repeated/common contexts, are
# retained; rare singletons are discarded.  Values are per 16k-token batch.
NGRAM_BATCH_LIMITS = {2: 1024, 3: 512, 4: 384}
ASSOC_BATCH_LIMIT = 512


class ImportCancelled(Exception):
    pass


class _ImportBuilder:
    def __init__(self, lang: str, batch_tokens: int = 20000):
        self.lang = lang
        self.batch_tokens = batch_tokens
        self.payload: dict = {"w": {}, "n": {}, "a": {}, "s": {}}
        self.tokens_in_batch = 0
        self.total_tokens = 0
        self.total_words = 0
        self.total_ngrams = 0
        self.last3 = ["<s>", "<s>", "<s>"]
        self.sent_len = 0
        self.sent_chars = 0
        self.pending_gap = ""
        self.in_sentence = False

    # ---- batch bookkeeping ----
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
        # End-of-sentence n-grams teach sentence structure and final punctuation.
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
        self.sent_chars = 0
        self.in_sentence = False
        self.last3 = ["<s>", "<s>", "<s>"]

    def feed_token(self, raw_word: str, capitalized: bool) -> None:
        w = raw_word.lower()
        if len(w) > 40:
            return
        if not self.in_sentence:
            self.in_sentence = True
            self.sent_len = 0
            self.last3 = ["<s>", "<s>", "<s>"]
        self.total_tokens += 1
        self.tokens_in_batch += 1
        self.sent_len += 1
        self.sent_chars += len(w)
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
        last3[0] = p2
        last3[1] = p1
        last3[2] = w

    def feed_text(self, text: str) -> None:
        """Process a complete chunk of text (may split at arbitrary character)."""
        text = normalize_apostrophes(text)
        last = 0
        for m in WORD_RE.finditer(text):
            gap = self.pending_gap + text[last:m.start()]
            if self.in_sentence and SENT_END_RE.search(gap):
                ending = gap
                self._end_sentence(ending)
            self.pending_gap = ""
            last = m.end()
            raw = m.group(0)
            if len(raw) <= 40:
                self.feed_token(raw, raw[0].isupper())
        self.pending_gap += text[last:]

    def finish(self) -> None:
        if self.in_sentence:
            self._end_sentence(self.pending_gap)
        self.pending_gap = ""

    def _prune_rare_contexts(self) -> None:
        """Bound per-batch context rows by keeping the most frequent entries."""
        nd = self.payload["n"]
        if nd:
            by_order: dict[int, list[tuple[tuple, int]]] = {}
            for key, count in nd.items():
                by_order.setdefault(key[0], []).append((key, count))
            kept_n: dict = {}
            for order, items in by_order.items():
                limit = NGRAM_BATCH_LIMITS.get(order, 384)
                if len(items) > limit:
                    items.sort(key=lambda kv: (-kv[1], kv[0]))
                    items = items[:limit]
                for key, count in items:
                    kept_n[key] = count
            self.payload["n"] = kept_n
        ad = self.payload["a"]
        if len(ad) > ASSOC_BATCH_LIMIT:
            items = sorted(ad.items(), key=lambda kv: (-kv[1], kv[0]))[:ASSOC_BATCH_LIMIT]
            self.payload["a"] = dict(items)

    def pop_batch(self) -> tuple[dict, int]:
        self._prune_rare_contexts()
        payload = finalize_payload(self.payload)
        toks = self.tokens_in_batch
        self.total_words += len(payload.get("w", {}))
        self.total_ngrams += len(payload.get("n", []))
        self.payload = {"w": {}, "n": {}, "a": {}, "s": {}}
        self.tokens_in_batch = 0
        return payload, toks


def import_text_file(path: str | Path, lang: str, store: PersonalStore | None = None,
                     progress: Callable[[dict], None] | None = None,
                     cancel_event=None, batch_tokens: int = 16000,
                     dataset_name: str | None = None,
                     timestamp: int | None = None) -> dict:
    """Import ``path`` into the personal model for ``lang``.

    Returns a summary dict.  Progress callback receives
    {bytes, total, tokens, batch, stage}.  Raises ImportCancelled if
    ``cancel_event`` becomes set; partial statistics are then rolled back.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    if lang not in ("en", "fr"):
        raise ValueError(f"unsupported language: {lang}")
    own_store = store is None
    store = store or PersonalStore()
    total_bytes = path.stat().st_size
    name = dataset_name or path.name
    dataset_id = store.create_dataset(name, str(path.resolve()), lang)
    builder = _ImportBuilder(lang, batch_tokens=batch_tokens)
    ts0 = int(timestamp or time.time())
    # A larger page cache for the bulk writer cuts random B-tree spills without
    # affecting the engine's own connections; restored to the previous value.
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
                text = carry + decoder.decode(raw)
                carry = ""
                # Never tokenise a word that straddles two chunks.
                m = PARTIAL_WORD_RE.search(text)
                if m and m.start() > 0:
                    carry = text[m.start():]
                    text = text[:m.start()]
                if text:
                    builder.feed_text(text)
                if builder.tokens_in_batch >= batch_tokens:
                    payload, toks = builder.pop_batch()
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
            payload, toks = builder.pop_batch()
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
        # Remove the dataset record and its already-written batches, then replay
        # remaining events so statistics are exactly as before the import.
        try:
            store.remove_dataset(dataset_id, progress=None)
        except Exception:
            pass
        raise
    except Exception:
        # A failed import must never leave partial statistics or a dangling
        # dataset behind: undo everything written so far, then report the error.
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


def import_in_background(path: str | Path, lang: str, progress=None, cancel_event=None,
                         store_path: str | None = None, **kw):
    """Start a daemon thread that imports the file with its own DB connection."""
    import threading
    result: dict = {}

    def run():
        st = PersonalStore(store_path) if store_path else PersonalStore()
        try:
            result["result"] = import_text_file(path, lang, st, progress=progress,
                                                cancel_event=cancel_event, **kw)
        except ImportCancelled as e:
            result["error"] = "cancelled"
        except Exception as e:  # pragma: no cover - surfaced to callers
            result["error"] = str(e)
        finally:
            st.close()

    t = threading.Thread(target=run, name="gboard-import", daemon=True)
    t.start()
    return t, result
