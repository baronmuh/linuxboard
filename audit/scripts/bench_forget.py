#!/usr/bin/env python3
"""Benchmark large-window rollback (forget recent learning).

Run: /usr/bin/python3 audit/scripts/bench_forget.py [MB]

Imports a synthetic MB-sized corpus timestamped 30 s ago, adds an older learned
word (100 uses an hour ago), then times `forget_recent(300)` and verifies the
older count survives while the recent import is fully reversed.
"""
from __future__ import annotations

import os
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def make_corpus(path: Path, target_bytes: int) -> None:
    words = ("development developer device devil develop the quick brown fox jumps over lazy dog "
             "photobioreactor calibration mixing report project team meeting data system user "
             "would like know see understand receive believe friend because people through "
             "le système fonctionne avec des données et des mots pour le projet aujourd'hui ").split()
    n = 0
    size = 0
    lines = []
    while size < target_bytes:
        phrase = " ".join(words[(n + j) % len(words)] for j in range(120))
        line = phrase.capitalize() + ".\n"
        lines.append(line)
        size += len(line.encode())
        n += 17
    path.write_text("".join(lines), encoding="utf-8")


def main() -> int:
    mb = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
    tmp = tempfile.mkdtemp(prefix="gb-forget-")
    os.environ["LINUXBOARD_HOME"] = tmp
    try:
        from linuxboard.importer import import_text_file
        from linuxboard.store import PersonalStore

        corpus = Path(tmp) / "corpus.txt"
        make_corpus(corpus, int(mb * 1024 * 1024))
        store = PersonalStore()
        now = int(time.time())
        store.record_event("en", "typing", {"w": {"hello": 100}}, ts=now - 3600,
                           session=1)
        t0 = time.perf_counter()
        res = import_text_file(corpus, "en", store, timestamp=now - 30, dataset_name="bench")
        import_s = time.perf_counter() - t0
        print(f"import: {res['tokens']:,} tokens in {import_s:.2f} s; events={len(store.list_datasets())} datasets")
        before = store.word_counts("en", "hello")
        before_imp = store.word_counts("en", "photobioreactor")
        db_mb = os.path.getsize(store.path) / 1e6
        t0 = time.perf_counter()
        res = store.forget_recent(seconds=300)
        forget_s = time.perf_counter() - t0
        after = store.word_counts("en", "hello")
        after_imp = store.word_counts("en", "photobioreactor")
        print(f"forget_recent(300): {forget_s:.2f} s; events={res.get('events')} deltas={res.get('deltas')}")
        print(f"old learned word hello: {before} -> {after} (must stay 100)")
        print(f"recent import word photobioreactor: {before_imp} -> {after_imp} (must become 0)")
        left_ds = len(store.list_datasets())
        print(f"datasets left: {left_ds}; db size before {db_mb:.1f} MB")
        print(f"peak RSS: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.1f} MB")
        ok = after == (0, 100) and after_imp == (0, 0) and left_ds == 0
        store.close()
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
