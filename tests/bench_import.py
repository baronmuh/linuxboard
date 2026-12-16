#!/usr/bin/env python3
"""Benchmark incremental corpus import and editing responsiveness.

Usage: /usr/bin/python3 tests/bench_import.py [megabytes]

Generates a synthetic corpus from the bundled seed sentences, imports it into a
throw-away personal model, and reports throughput, peak RSS, database size and
the latency of typing suggestions taken concurrently from a second connection.
"""
from __future__ import annotations

import json
import os
import random
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def make_corpus(path: Path, target_bytes: int):
    seed_path = ROOT / "data" / "seed_en.txt"
    base = seed_path.read_text(encoding="utf-8") if seed_path.exists() else ""
    fillers = [
        "The calibration procedure requires careful measurement and consistent documentation.",
        "During the project review the team discussed performance, reliability and privacy.",
        "Photobioreactor cultures need controlled lighting, mixing and temperature monitoring.",
        "Please review the attached proposal and send your comments before the next meeting.",
        "Modern desktop software should remain responsive, predictable and unobtrusive.",
        "Les étudiants préparent leur présentation avec des exemples précis et structurés.",
    ]
    rnd = random.Random(42)
    chunks = [base] if base else []
    size = sum(len(c.encode("utf-8")) for c in chunks)
    with open(path, "w", encoding="utf-8") as f:
        if base:
            f.write(base)
        while size < target_bytes:
            line = rnd.choice(fillers)
            f.write(line + "\n")
            size += len(line.encode("utf-8")) + 1


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def reader_mode(home: str, out: str, stop: str) -> int:
    """Separate process: behaves like the live engine while the importer runs."""
    os.environ["GBOARD_HOME"] = home
    from gboard_linux.prediction import PredictionEngine
    from gboard_linux.store import PersonalStore
    from gboard_linux import config

    rs = PersonalStore()
    pe = PredictionEngine(rs)
    st = config.load_settings()
    probes = ["recieve", "development", "the", "would", "etre"]
    pe.suggest("dev", [], False, st)
    samples = []
    i = 0
    while not os.path.exists(stop):
        t0 = time.time()
        p0 = time.perf_counter()
        pe.suggest(probes[i % len(probes)], ["i", "would"], False, st)
        ms = (time.perf_counter() - p0) * 1000.0
        samples.append((t0, ms))
        i += 1
        time.sleep(0.002)
    Path(out).write_text(json.dumps(samples))
    rs.close()
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--reader":
        return reader_mode(sys.argv[2], sys.argv[3], sys.argv[4])
    mb = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    target = int(mb * 1024 * 1024)
    scratch = Path(os.environ.get("TMPDIR", "/tmp")) / "gboard_bench"
    scratch.mkdir(parents=True, exist_ok=True)
    corpus = scratch / "corpus.txt"
    home = tempfile.mkdtemp(prefix="gbench-")
    os.environ["GBOARD_HOME"] = home
    from gboard_linux.importer import import_text_file
    from gboard_linux.prediction import PredictionEngine
    from gboard_linux.store import PersonalStore
    from gboard_linux import config

    t0 = time.time()
    make_corpus(corpus, target)
    gen_s = time.time() - t0
    size_mb = corpus.stat().st_size / (1024 * 1024)
    print(f"corpus: {corpus} — {size_mb:.1f} MB generated in {gen_s:.1f} s")

    store = PersonalStore()
    store.close()
    out = str(scratch / "reader_samples.json")
    stop = str(scratch / "reader.stop")
    try:
        os.unlink(stop)
    except FileNotFoundError:
        pass
    try:
        os.unlink(out)
    except FileNotFoundError:
        pass
    env = dict(os.environ)
    env["GBOARD_HOME"] = home
    reader = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--reader", home, out, stop],
                              env=env)
    time.sleep(0.8)
    store = PersonalStore()
    progress = []
    t_import_start = time.time()
    t0 = time.time()
    res = import_text_file(corpus, "en", store, dataset_name="bench",
                           progress=lambda d: progress.append((time.time() - t0, d["tokens"], d["bytes"])))
    elapsed = time.time() - t0
    t_import_end = time.time()
    Path(stop).write_text("stop")
    reader.wait(timeout=10)
    raw = json.loads(Path(out).read_text()) if Path(out).exists() else []
    lat = sorted(ms for (ts, ms) in raw if t_import_start <= ts <= t_import_end)
    total_samples = len(lat)
    lat_all = sorted(ms for (_ts, ms) in raw)

    def pct(arr, p):
        return arr[min(len(arr) - 1, int(len(arr) * p))] if arr else 0.0

    print(f"import: {res['tokens']:,} tokens in {elapsed:.2f} s = {res['tokens_per_second']:,} tokens/s "
          f"({res['batches']} batches, {size_mb / max(elapsed, 0.001):.2f} MB/s)")
    print(f"progress callbacks: {len(progress)}  first batch at {progress[0][0]:.2f} s" if progress else "no progress")
    print(f"peak RSS (importer process): {rss_mb():.0f} MB")
    print(f"database size: {Path(home, 'data', 'personal.db').stat().st_size / 1e6:.1f} MB")
    print(f"separate live-engine process during import: {total_samples:,} probes; median {pct(lat, 0.5):.2f} ms, "
          f"p95 {pct(lat, 0.95):.2f} ms, p99 {pct(lat, 0.99):.2f} ms, max {lat[-1] if lat else 0:.2f} ms")
    print(f"live-engine process overall: n={len(lat_all):,}; median {pct(lat_all, 0.5):.2f} ms, "
          f"p95 {pct(lat_all, 0.95):.2f} ms")
    # verify the personalisation actually took effect
    from gboard_linux.engine import TypingSession
    from gboard_linux import config as _config
    settings = _config.load_settings()
    engine_store = PersonalStore()
    sess = TypingSession(engine_store, settings, PredictionEngine(engine_store))
    for ch in "photobio":
        sess.handle_char(ch)
    print("completion after import:", sess.ui()["preedit"], "| candidates:", [c["text"] for c in sess.ui()["candidates"][:5]])
    engine_store.close()
    store.close()
    shutil.rmtree(home, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
