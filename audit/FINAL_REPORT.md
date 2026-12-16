# Final audit report — Gboard for Linux

**Final state:** all fixes and evidence are in this repository; baseline is
commit `6d6dfd0`. This report distinguishes verified, partially verified and
untested requirements. Every number below comes from a log under
`audit/evidence/`; commands are in `audit/README.md`.

## 1. What the application is

A local, native IBus input-method engine for Linux written in Python with
GTK/Adwaita. Architecture (unchanged, cleaned up):

* `engine.py` — framework-independent typing/selection state machine.
* `prediction.py` + `base.py` — completion, next-word, autocorrect, French
  accents, personal boosts; immutable read-only SQLite base dictionaries for
  English/French.
* `store.py` — personal SQLite model (WAL) with a timestamped delta event ledger
  for exact time-window rollback, export/import, retention pruning.
* `importer.py` — chunked, batched, cancellable `.txt` import with rollback and
  bounded rare-context retention.
* `ibus_engine.py` + `panel.py` — real IBus engine: native preedit/candidate
  API, X11 override-redirect suggestion overlay (GTK3), native IBus lookup fallback
  on Wayland; shortcuts, content-type output, app exclusions.
* `gui.py` (GTK4/Adwaita, 10 pages), `cli.py`, `tray.py`, `config.py`.

No network modules, clipboard APIs, synthetic-input APIs or global keyboard
hooks exist in the runtime (`evidence/final/security_scan.log`).

## 2. Before/after measurements

Xvfb 1280×800 container, same benchmark scripts; baseline logs in
`evidence/baseline/`, final logs in `evidence/final/`.

| Metric | Baseline (`6d6dfd0`) | Final | Change |
|---|---|---|---|
| Cold start (settings+store+base_en) | 35.92 ms (single sample) | 42.81 ms (single sample) | +6.9 ms; within single-sample noise, no regression found in per-key work |
| Cold-cache unique prefix `de` | 15.143 ms | 7.251 ms | −52% |
| Cold-cache `recieve` | 12.658 ms | 4.817 ms | −62% |
| Cold-cache `adn` | 7.535 ms | 5.056 ms | −33% |
| Typing passage (158 chars), all events median / p95 / p99 / max | 0.138 / 0.645 / 0.825 / 0.857 ms | **0.124 / 0.604 / 0.759 / 0.814 ms** | median −10%, p99 −8% |
| Warmed repeated typing max | 36.786 ms | **1.021 ms** | −97% (prewarm/index prep) |
| cProfile (3× passage) | 350,637 calls / 0.190 s | **239,679 calls / 0.147 s** | −32% calls, −23% time |
| Benchmark process peak RSS (incl. base dicts) | 87.1 MB | **80.4 MB** | −7.7% |
| 20 MB import throughput | 379,961 tok/s (6.79 s) | **381,213 tok/s (6.77 s)** | parity |
| 20 MB importer RSS / live-engine max during import | 22 MB / 8.57 ms | **21 MB / 0.97 ms** | live max −89% |
| 20 MB `forget_recent(300)` | 0.39 s | **0.06 s** | −85% |
| Install → doctor → uninstall in temp prefix | uninstall ignored `--prefix` (F-31) | **fixed, user home untouched** | `evidence/final/install.log` |
| High-diversity 2.1 MB random text: DB / import / rollback | 86.2 MB / 8.51 s / **timeout >45 s** | **1.7 MB / 1.86 s / 0.13 s** | bounded (F-22) |
| High-diversity 6.3 MB random text: DB / import / rollback | exploratory: 256.7 MB / 42.9 s / timeout >77 s | **3.6 MB / 5.89 s / 0.30 s** | bounded |
| Unit/adapter tests | 67 | **104** | +37 |
| GUI functional checks | 25 | **116** | +91 |
| Real E2E checks | E2E baseline pass | **33** | +new coverage |

Memory stress (`final/stress_typing_memory.log`): 12,000 words / 97,119 key
events in 20.5 s, median 0.139 ms, p95 0.370 ms, p99 0.425 ms, max 1.66 ms;
RSS 35.6 → 39.8 MB over 12k words (+1.8 MB after warmup, no unbounded growth);
DB 4.15 MB.

## 3. Changes and defects fixed

Commits after the baseline: see `git rev-list --count 6d6dfd0..HEAD` (list in `audit/README.md`). Main areas:

**Correctness / security / privacy**

* **F-21 (critical, found by new E2E):** leaving a field mid-composition with
  `lang` preedit then focusing a password entry inserted `lang` **into the
  password field** because IBus routed the focus-out `CommitText` to the newly
  focused widget. Fixed by discarding an uncommitted preedit on focus-out and
  on entering password/PIN/private/terminal-excluded fields; same-field caret
  reset still commits raw text. Verified by two real GTK4 E2E scenarios (F6
  and direct mouse click) and three unit tests.
* **F-01/F-02:** settings validation made total and type-safe (previously 7
  crashes / 3 wrong acceptances on malformed JSON).
* **F-25:** config/data dirs `0700`, personal DB/WAL and exported models `0600`.
* **F-24:** CLI/vocabulary search now lists blocked-only words so they can be
  reviewed/unblocked; invalid CLI errors print cleanly.
* **F-27:** shortcut specs are validated/normalized in config; malformed input
  falls back safely.

**Prediction / engine**

* Independent typo/accent correction toggles; `max_candidates` and
  `show_predictions_after_space` now honoured; import-weight-aware next-word
  denominator; sentence-length tracking fix; next-word/space semantics retained.
* Key-release swallowing fixed: only releases whose key press was actually
  consumed are swallowed, matched by keycode (shift-order safe), fixing F-09.
* Prewarm of base index maps during idle, base connections closed cleanly,
  post-key GTK4 reset no longer re-renders (fixes lost characters/stutter).

**Store / import / rollback**

* `forget_recent`: exact aggregate reversal, language filters applied to
  imports, mixed import+typing aggregation tests, explicit `ValueError` for
  missing windows, restored-stat counts, dataset removal semantics.
* **F-22:** per-batch pruning prevents rare n-gram/association explosion (top
  1,024/512/384 n-grams by order + 512 associations per batch; all word
  frequencies and repeated/common contexts retained).
* **F-05:** rollback uses temp-table joins instead of per-chunk OR scans
  (20 MB rollback 0.39 → 0.06 s; 2.1 MB random >45 s → 0.13 s).
* **F-12:** any import error or cancellation rolls back every batch already
  written; cache size restored.
* Case-normalised word API, self-import guard, search limit/offset clamps,
  retention pruning (`history_days`) invoked at startup, periodic timer and on
  settings change.

**Panel / GUI / CLI / tray**

* **F-26:** switching panel mode to native/Wayland now closes the GTK3 overlay
  and releases its CSS provider; panel size updates live when only the size
  changes; E2E verifies mode switch while composing keeps preedit.
* **F-23:** signal race in the language combo (`set_model` emitted
  `notify::selected` with stale `_primary_values`) reset languages/primary;
  fixed with loading guard; full GUI control matrix now tested.
* **F-06/F-20:** dataset import time uses `imported_at`; cancel button state
  fixed; external settings refresh app list; custom retention values displayed.
* **F-13:** X11 app detection ctypes signatures completed; reparenting WM
  frames resolved to client identifiers; stale windows handled without Xlib
  fatal errors; real Xvfb/openbox functional test.
* **F-10/F-11/F-16/F-18:** tray settings mtime/inode cache (no JSON parse every
  600 ms), database/css cleanup, CLI clean errors. Dead code and unused imports
  removed (F-17/F-19/F-27).

## 4. Test results (final, all executed)

| Suite | Result | Log |
|---|---|---|
| Unit + IBus adapter | **104 passed** | `evidence/final/unittest.log` |
| Real GTK4/IBus E2E (Xvfb, openbox, D-Bus, real IBus panel) | **33 checks passed** | `evidence/final/e2e.log` |
| GUI functional, real GTK4 window | **116 checks passed** | `evidence/final/gui_functional.log` |
| CLI functional, every subcommand | **30 checks passed** | `evidence/final/cli_functional.log` |
| X11 panel functional | **10 checks passed** | `evidence/final/panel_functional.log` |
| Tray functional | **11 checks passed** | `evidence/final/tray_functional.log` |
| Focused-app X11 functional | **9 checks passed** | `evidence/final/apps_functional.log` |
| Import benchmark 20 MB | 381,213 tok/s, 21 MB RSS | `evidence/final/bench_import.log` |
| Rollback benchmark 20 MB | 0.06 s | `evidence/final/bench_forget.log` |
| Scaling probes 2.1/6.3 MB | 0.13 s / 0.30 s rollback | `evidence/final/import_scaling_*.log` |
| Memory stress 12k words | RSS +1.8 MB, p99 0.425 ms | `evidence/final/stress_typing_memory.log` |
| Security scan | clean | `evidence/final/security_scan.log` |

E2E coverage includes: completion/Space, next-word non-auto-accept, Tab/arrow/
Enter selection, Escape passthrough, autocorrection, mouse click suggestion
without focus loss, password/terminal fields, global shortcuts, per-app
exclusion, disable/re-enable, rapid typing, live panel size/mode hot-reload,
active composition → password (F6 and direct click), mid-composition disable.
Screenshots: `evidence/final/screenshots/` and `docs/screenshots/`.

## 5. Remaining limitations / untested or partially verified

1. **Wayland runtime is not exercised end-to-end.** No Wayland compositor or
   desktop session exists in this container. The Wayland branch (hide X11
   overlay, push native IBus lookup table) is covered by adapter unit tests only;
   actual placement/native popup on GNOME/KDE Wayland is **untested**. On
   Wayland per-app exclusions cannot identify native apps (`None`), whitelist
   mode fails closed (assistance off until app identification exists), and
   shortcuts only work in apps that route keys to IBus.
2. **Non-GTK toolkits untested.** Qt, Electron, browsers and text editors are
   not installed. Integration relies on the standard IBus protocol and is
   **untested** outside the real GTK4 client; X11 app detection was exercised
   with the GTK4 test client and openbox.
3. **Tray indicator host untested visually.** Menu/icon/tooltip/cache logic is
   tested under Xvfb (11 checks), but this container has no XEmbed/StatusIcon
   host or GNOME Shell; actual tray integration is **partially verified**.
4. **Modal dialogs** (confirmation, custom duration, file choosers) were not
   clicked through by an automated pointer; their underlying handlers are
   covered directly and by unit/CLI tests. Non-modal controls are all exercised.
5. **Focus-change tradeoff:** an unfinished preedit is discarded when focus
   leaves a field (security fix F-21), so a half-typed word is lost on a focus
   switch; same-field caret moves commit it. This is documented in README.
6. **Import pruning is an approximation:** rare one-off n-grams/skip-grams are
   dropped per batch to bound storage/rollback (all words and repeated/common
   contexts kept). Uncommon phrase associations occurring once per batch may be
   absent from next-word predictions.
7. **Rollback ledger growth:** the ledger stores compressed word/context/counter deltas (not full sentences) at about 0.35 KB per committed word (4.15 MB /
   12k words measured); 30-day default retention can grow for very heavy typists
   until pruned; DB pages are reused but the file is not VACUUMed automatically.
8. **Cold-start number** is a single sample (42.8 ms final vs 35.9 ms baseline);
   no multi-run confidence interval. Warm per-key latency and profile improved.
9. **Test harness uses xdotool** to generate real X11 input in E2E; the runtime
   application itself uses no synthetic input, clipboard or interception.

## 6. Independent verification

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh
/usr/bin/python3 -m unittest discover -s tests -v
bash tests/e2e/run_e2e.sh
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
/usr/bin/python3 tests/e2e/cli_functional.py
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py 20
git log --oneline
```

Raw evidence and exact expected outputs are in `audit/evidence/`; every fix is
isolated in a small commit listed in `audit/README.md` and cross-referenced in
`audit/FINDINGS.md`.
