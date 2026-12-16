#!/usr/bin/env python3
"""Reproducible suggestion-pipeline benchmark and profiler.

Run:  /usr/bin/python3 audit/scripts/bench_prediction.py [--profile]

Measures:
  * TypingSession key/space handling latency on a realistic typed passage
    (including a misspelling that triggers autocorrect candidate generation).
  * PredictionEngine.suggest latency split by buffer/context.
  * Cold start time (store + base model load + first suggestion).
  * Peak RSS of this process.
  * Optional cProfile cumulative report for typing a passage and corrections.
"""
from __future__ import annotations

import cProfile
import io
import os
import pstats
import resource
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    return s[min(len(s) - 1, int(len(s) * p))]


def main() -> int:
    do_profile = "--profile" in sys.argv
    cold_first = "--cold-first" in sys.argv
    home = tempfile.mkdtemp(prefix="gb-bench-")
    os.environ["GBOARD_HOME"] = home
    try:
        from gboard_linux import config
        from gboard_linux.engine import TypingSession
        from gboard_linux.prediction import PredictionEngine
        from gboard_linux.store import PersonalStore

        t0 = time.perf_counter()
        settings = config.load_settings()
        store = PersonalStore()
        store.reset_learning(keep_manual=False, keep_blocked=False)
        pred = PredictionEngine(store)
        base = pred.base("en")
        prepared = hasattr(base, "prepare")
        if prepared:
            base.prepare()
        if cold_first:
            t = time.perf_counter_ns()
            r = pred.suggest("de", [], False, settings)
            ms = (time.perf_counter_ns() - t) / 1e6
            print(f"first prefix 'de' after base load (prepare={prepared}): {ms:.3f} ms  cands={len(r['candidates'])}")
            return 0
        cold_ms = (time.perf_counter() - t0) * 1000.0
        print(f"cold start (settings+store+base_en load): {cold_ms:.2f} ms")

        # --- prediction engine microbenchmarks -----------------------------
        pred.suggest("dev", [], False, settings)  # warm caches
        cases = [
            ("completion prefix 'd'", "d", [], False),
            ("completion prefix 'de'", "de", [], False),
            ("completion prefix 'dev'", "dev", [], False),
            ("completion prefix 'devel'", "devel", [], False),
            ("completion prefix 'developm'", "developm", [], False),
            ("misspelling 'recieve'", "recieve", [], False),
            ("misspelling 'adn'", "adn", [], False),
            ("context next-word after 'I would like to'", "", ["i", "would", "like", "to"], False),
            ("context correction 'resume' after 'je'", "resume", ["je"], False),
        ]
        print("\nPredictionEngine.suggest (warm cache, 400 iterations each):")
        for label, buf, ctx, sstart in cases:
            pred.suggest(buf, ctx, sstart, settings)
            lat = []
            for _ in range(400):
                t = time.perf_counter_ns()
                pred.suggest(buf, ctx, sstart, settings)
                lat.append((time.perf_counter_ns() - t) / 1e6)
            cands = pred.suggest(buf, ctx, sstart, settings)["candidates"]
            print(f"  {label:42s} median {statistics.median(lat):6.3f} ms  p95 {pct(lat, .95):6.3f} ms  "
                  f"max {max(lat):6.3f} ms  cands={len(cands)}")

        # cold cache per keystroke (mimics a fresh prefix never seen before)
        print("\nCold-cache suggest per prefix (fresh PredictionEngine each line):")
        for prefix in ("d", "de", "dev", "deve", "devel", "recieve", "adn"):
            st2 = PersonalStore(os.path.join(home, "cold.db"))
            pe2 = PredictionEngine(st2)
            pe2.base("en")
            # bump generation by new instance is not needed: empty cache
            t = time.perf_counter_ns()
            r = pe2.suggest(prefix, ["i", "would"], False, settings)
            ms = (time.perf_counter_ns() - t) / 1e6
            print(f"  prefix {prefix!r:10s} {ms:8.3f} ms  cands={len(r['candidates'])}")
            st2.close()

        # cold prediction caches with the already-warmed base model (what a user
        # sees after the engine's idle prewarm has run)
        print("\nCold prediction cache, base model already warmed:")
        base_en = pred.base("en")
        if hasattr(base_en, "prepare"):
            base_en.prepare()
        for prefix in ("d", "de", "dev", "deve", "devel", "develop", "recieve", "adn",
                       "photobio", "zyzzyva", "q"):
            pred.invalidate()
            t = time.perf_counter_ns()
            r = pred.suggest(prefix, [], False, settings)
            ms = (time.perf_counter_ns() - t) / 1e6
            print(f"  prefix {prefix!r:10s} {ms:8.3f} ms  cands={len(r['candidates'])}")

        # --- typing session latency ----------------------------------------
        sess = TypingSession(store, settings, PredictionEngine(store))
        passage = ("The quick brown fox jumps over the lazy dog. "
                   "I would like to recieve a clear report about development. "
                   "She adjusted the photobioreactor calibration carefully.")
        key_lat, sp_lat = [], []
        # warm up
        for ch in "hello":
            sess.handle_char(ch)
        sess.handle_space()
        sess.reset()
        for ch in passage:
            t = time.perf_counter_ns()
            if ch == " ":
                sess.handle_space()
                sp_lat.append((time.perf_counter_ns() - t) / 1e6)
            else:
                sess.handle_char(ch)
                key_lat.append((time.perf_counter_ns() - t) / 1e6)
        all_lat = sorted(key_lat + sp_lat)
        print(f"\nTypingSession passage ({len(passage)} chars, {len(sp_lat)} spaces):")
        print(f"  key events:   n={len(key_lat)} median {statistics.median(key_lat):.3f} ms  "
              f"p95 {pct(key_lat, .95):.3f} ms  max {max(key_lat):.3f} ms")
        print(f"  space events: n={len(sp_lat)} median {statistics.median(sp_lat):.3f} ms  "
              f"p95 {pct(sp_lat, .95):.3f} ms  max {max(sp_lat):.3f} ms")
        print(f"  all events:   median {statistics.median(all_lat):.3f} ms  p95 {pct(all_lat, .95):.3f} ms  "
              f"p99 {pct(all_lat, .99):.3f} ms  max {max(all_lat):.3f} ms")

        # steady-state repeated sentence (learned words, warm caches, as in the
        # engine where idle prewarm has prepared the base model indexes)
        pred_warm = PredictionEngine(store)
        pred_warm.base("en").prepare()
        sess2 = TypingSession(store, settings, pred_warm)
        warm = []
        for _ in range(3):
            for ch in "the development team recieve reports about the project ":
                t = time.perf_counter_ns()
                if ch == " ":
                    sess2.handle_space()
                else:
                    sess2.handle_char(ch)
                warm.append((time.perf_counter_ns() - t) / 1e6)
        print(f"  warmed repeated typing (n={len(warm)}): median {statistics.median(warm):.3f} ms  "
              f"p95 {pct(warm, .95):.3f} ms  p99 {pct(warm, .99):.3f} ms  max {max(warm):.3f} ms")

        rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        print(f"peak RSS (this process incl. base dicts): {rss_mb:.1f} MB")

        if do_profile:
            st3 = PersonalStore(os.path.join(home, "prof.db"))
            s3 = TypingSession(st3, settings, PredictionEngine(st3))
            pr = cProfile.Profile()
            pr.enable()
            for _ in range(3):
                for ch in "I would like to recieve the development report adn resume ":
                    if ch == " ":
                        s3.handle_space()
                    else:
                        s3.handle_char(ch)
            pr.disable()
            sio = io.StringIO()
            ps = pstats.Stats(pr, stream=sio).sort_stats("cumulative")
            ps.print_stats(35)
            print("\n--- cProfile: typing 3x passage (cumulative, top 35) ---")
            print(sio.getvalue())
            st3.close()
        store.close()
        return 0
    finally:
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
