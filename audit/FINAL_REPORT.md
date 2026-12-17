# Final audit report — Gboard for Linux

> **Historical phase report.** This file is kept as immutable evidence for an earlier phase; current behavior, contracts and architecture are defined in [`docs/SPEC.md`](../docs/SPEC.md), [`docs/CONTRACTS.md`](../docs/CONTRACTS.md), [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) and [`docs/STATUS.md`](../docs/STATUS.md). Counts/behavior below may be superseded.


**Final state:** all fixes and evidence are in this repository; baseline is
commit `6d6dfd0`. This report distinguishes verified, partially verified and
untested requirements. Every number below comes from a log under
`audit/evidence/`; commands are in `audit/README.md`.

> **Latest universal-language phase (authoritative over earlier phases):**
> English is now the only bundled/default language; any language can be added
> and learned from `.txt` imports with no source changes (import-only Unicode
> word/grapheme engine, RTL/combining/continuous-script support), the GUI/CLI
> language manager and the language-adaptive dataset assistant are complete.
> Current suites: **143 unit**, **133 GUI**, CLI 30, panel 10, tray 11, apps 9,
> real E2E 40/40 at both 2 ms and 1 ms delay. Research and comparisons are in
> `audit/RESEARCH.md`; full multilingual evidence, benchmarks, architecture and
> limitations are in **`audit/UNIVERSAL_REPORT.md`** and
> `audit/evidence/universal/`. Where this file differs from the universal
> report (e.g. French in the default install or old counts), the universal
> report is authoritative.
>
> **Previous architecture phase (historical, read together with this report):** the
> data-driven learning rewrite and personalized dataset assistant are complete
> in commits `65e6e21`, `0116cbb`, `a3c5512`, `d37b181`, `b03e77b`, `c0dd68e`.
> Current suites: **133 unit**, **127 GUI**, CLI 30, panel 10, tray 11, apps 9,
> real E2E all pass at 2 ms and 1 ms key delay. Held-out metrics, current
> latency/memory numbers, trade-offs and reproduction commands are in
> **`audit/ARCHITECTURE_REPORT.md`** and `audit/evidence/architecture/`; where
> numbers differ from the historical UX-phase table below, the architecture
> report is authoritative.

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
| Cold start (settings+store+base_en) | 35.92 ms (single sample) | 40.58 ms (single sample) | +4.7 ms; single-sample noise, no regression found in per-key work |
| Cold-cache unique prefix `de` | 15.143 ms | 7.618 ms | −50% |
| Cold-cache `recieve` | 12.658 ms | 5.219 ms | −59% |
| Cold-cache `adn` | 7.535 ms | 4.818 ms | −36% |
| Typing passage (158 chars), all events median / p95 / p99 / max | 0.138 / 0.645 / 0.825 / 0.857 ms | **0.139 / 0.541 / 0.702 / 0.767 ms** | median parity, p99 −15%, max −11% |
| Warmed repeated typing max | 36.786 ms | **1.077 ms** | −97% (prewarm/index prep) |
| cProfile (3× passage) | 350,637 calls / 0.190 s | **243,759 calls / 0.150 s** | −30% calls, −21% time |
| Benchmark process peak RSS (incl. base dicts) | 87.1 MB | **80.2 MB** | −7.9% |
| 20 MB import throughput | 379,961 tok/s (6.79 s) | **378,429 tok/s (6.82 s)** | parity (within noise) |
| 20 MB importer RSS / live-engine max during import | 22 MB / 8.57 ms | **21 MB / 0.86 ms** | live max −90% |
| 20 MB `forget_recent(300)` | 0.39 s | **0.06 s** | −85% |
| Install → doctor → uninstall in temp prefix | uninstall ignored `--prefix` (F-31) | **fixed, user home untouched** | `evidence/final/install.log` |
| High-diversity 2.1 MB random text: DB / import / rollback | 86.2 MB / 8.51 s / **timeout >45 s** | **1.7 MB / 2.03 s / 0.12 s** | bounded (F-22) |
| High-diversity 6.3 MB random text: DB / import / rollback | exploratory: 256.7 MB / 42.9 s / timeout >77 s | **3.6 MB / 6.01 s / 0.29 s** | bounded |
| Unit/adapter tests | 67 | **125** (historical UX phase); **133** current architecture phase | +58 / +66 |
| GUI functional checks | 25 | **119** (historical UX phase); **127** current | +94 / +102 |
| Real E2E checks | E2E baseline pass | **40** (also 40 at 1 ms key delay) | +new UX/edit coverage |
| Held-out intelligence evaluation | baseline `evidence/intelligence_baseline/eval.txt` | **see `ARCHITECTURE_REPORT.md` §5.1** | completion keys +7–34%, EN imported top-5 .233→.257, FR base top-5 .253→.262, false corrections EN .013→.008/FR 0 |
| Typing latency / RSS current phase | historical final 0.139 ms / 80.2 MB | 0.245 ms median, 1.979 ms p99 / 97.4 MB | trade-off disclosed in `ARCHITECTURE_REPORT.md` §5–6 |

Memory stress (`final/stress_typing_memory.log`): 12,000 words / 97,119 key
events in 21.24 s, median 0.142 ms, p95 0.380 ms, p99 0.440 ms, max 2.47 ms;
RSS 33.9 → 39.6 MB over 12k words (+3.1 MB after warmup, no unbounded growth
within the 20 MB assertion); DB 4.15 MB.

## 3. Changes and defects fixed

Commits after the baseline: 42 code/test/doc commits plus audit-evidence
updates (`git rev-list --count 6d6dfd0..HEAD`; full list in `audit/README.md`),
of which 12 are UX-refinement commits. Main areas:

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

**UX audit (daily-typing refinement; F-32…F-45)**

Three previously validated UX fixes (numeric/phone/URL/email passthrough,
hidden-completion acceptance, French elision correction) plus ten further
subtle improvements found by a proactive UX audit:

* **Numeric/phone/URL/email fields** receive untouched keys (no preedit/panel,
  Space inserted once) — `8f5bba2`, unit + E2E F11.
* **A completion not rendered inline is never auto-accepted by Space** —
  `fd752a4`, toggle/cache tests.
* **In-place editing of committed words** (the "maman" → Backspace twice →
  "mam" scenario): caret classification via surrounding text, suggestions adapt
  to the edited prefix, Tab/arrows/Enter/click/Space accept and replace exactly
  `len(edit_word)` characters via native IBus `DeleteSurroundingText` +
  `CommitText`. No preedit duplication, no relearning when only a trailing
  space is restored, clean exit on unhandled keys — `096cc5d`, `3eecd5a`,
  `0cc3beb`; unit tests + real GTK4 E2E "backspacing into a committed word" /
  "Space replaces the edited committed word once" (`e2e.log` 36–37).
* **Quiet, context-correct suggestions**: mid-word typing is literal, resting
  at a word end shows no insertable next-word predictions, empty fields and
  blank sentence starts stay quiet, and context resets at sentence boundaries
  and newlines instead of bleeding previous sentences — `096cc5d`, `8f410f0`.
* **French**: elisions (`l'ecole`, `j'espere`, `l'hopital`, `jusqu'a`) get
  accent correction; correctly spelled valid words (`mange`, `regarde`, `la`,
  `ou`, `a`) are no longer silently rewritten to accented homographs (still
  offered as explicit panel choices); clearly unaccented forms (`ca`, `tres`,
  `deja`, `etre`, `recu`, `voila`) remain confident corrections — `c17d110`,
  `f4adf0e`; unit + E2E.
* **English pronoun `i` → `I`** — `f4adf0e`; unit + E2E.
* **Auto-capitalization is presentational**: it capitalizes suggestions at
  sentence start (including after opening/closing quotes and brackets) but
  never rewrites raw lowercase text the user actually typed — `c17d110`,
  `2cc9942`, `ea6d100`.
* **Quoted words** (`'hello'`) learn/contextualise `hello` without surrounding
  apostrophes — `19e8628`.
* **GUI**: removed duplicate `auto_capitalize` and `start_at_login` controls,
  clarified completion labels, disabled the suffix colour picker unless the
  "Grey text" style is active — `1feeabd`, `2cc9942`; GUI functional 119/119.
* **Rapid typing** re-verified at 1 ms xdotool key delay (40/40 E2E); the
  earlier baseline failure was a test-state race (checking preedit before the
  client signal), not dropped characters — `52a3b11`, `e2e_delay1.log`.

## 4. Test results (final, all executed)

| Suite | Result | Log |
|---|---|---|
| Unit + IBus adapter | **125 passed** | `evidence/final/unittest.log` |
| Real GTK4/IBus E2E (Xvfb, openbox, D-Bus, real IBus panel) | **40 checks passed** | `evidence/final/e2e.log` |
| Real GTK4/IBus E2E at 1 ms synthetic key delay | **40 checks passed** | `evidence/final/e2e_delay1.log` |
| GUI functional, real GTK4 window | **119 checks passed** | `evidence/final/gui_functional.log` |
| CLI functional, every subcommand | **30 checks passed** | `evidence/final/cli_functional.log` |
| X11 panel functional | **10 checks passed** | `evidence/final/panel_functional.log` |
| Tray functional | **11 checks passed** | `evidence/final/tray_functional.log` |
| Focused-app X11 functional | **9 checks passed** | `evidence/final/apps_functional.log` |
| Import benchmark 20 MB | 378,429 tok/s, 21 MB RSS | `evidence/final/bench_import.log` |
| Rollback benchmark 20 MB | 0.06 s | `evidence/final/bench_forget.log` |
| Scaling probes 2.1/6.3 MB | 0.12 s / 0.29 s rollback | `evidence/final/import_scaling_*.log` |
| Memory stress 12k words | RSS +3.1 MB after warmup, p99 0.440 ms | `evidence/final/stress_typing_memory.log` |
| Security scan | clean | `evidence/final/security_scan.log` |

E2E coverage includes: completion/Space, next-word non-auto-accept, Tab/arrow/
Enter selection, Escape passthrough, autocorrection, French elision/valid-word
protection, English pronoun capitalisation, in-place edit/backspace/Space
replacement, mouse click suggestion without focus loss, numeric-field
passthrough, password/terminal fields, global shortcuts, per-app exclusion,
disable/re-enable, rapid typing, live panel size/mode hot-reload, active
composition → password (F6 and direct click), mid-composition disable.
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
8. **Cold-start number** is a single sample (40.6 ms final vs 35.9 ms baseline);
   no multi-run confidence interval. Warm per-key latency and profile improved.
9. **Test harness uses xdotool** to generate real X11 input in E2E; the runtime
   application itself uses no synthetic input, clipboard or interception.
10. **In-place editing** requires the application to expose surrounding text
    and implement `DeleteSurroundingText`; verified on GTK4, not yet on
    Qt/Electron browsers/editors. Edit-mode suggestions are panel-only (no
    inline suffix can be shown without duplicating an already-committed word).
    On unsupported toolkits, suggestions simply stay at the normal word
    boundary and in-place replacement is not attempted.
11. **UX policy choices:** French accents on valid homographs (`mange`/`mangé`,
    `la`/`là`) are panel-only, not automatic; users can still choose them with
    Tab/click. Presentational auto-capitalization never rewrites raw lowercase
    typing. Both are deliberate daily-typing safety choices documented in
    `FINDINGS.md` (F-37/F-38).

## 5b. Latest architecture phase

The statistical learning architecture, pretraining improvements and
personalized dataset assistant are documented in
**`audit/ARCHITECTURE_REPORT.md`**. That report lists the removed hardcoded
rules (alphabets, keyboard-adjacency tables, language accent branches, English
`i` handling), the learned components, independent evaluation results,
remaining trade-offs, current test counts and reproduction commands. Evidence
is in `audit/evidence/architecture/`; baseline evaluation is in
`audit/evidence/intelligence_baseline/`.

## 6. Independent verification

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh
/usr/bin/python3 -m unittest discover -s tests -v
bash tests/e2e/run_e2e.sh
GBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
/usr/bin/python3 tests/e2e/cli_functional.py
/usr/bin/python3 audit/scripts/evaluate_intelligence.py --out /tmp/eval.txt --json /tmp/eval.json
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py
git log --oneline
```

Raw evidence and exact expected outputs are in `audit/evidence/`; every fix is
isolated in a small commit listed in `audit/README.md` and cross-referenced in
`audit/FINDINGS.md`.
