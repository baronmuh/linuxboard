# Engineering audit — evidence and reproduction

Baseline commit: `6d6dfd0` ("baseline: initial LinuxBoard implementation").
Latest architecture phase: commits `65e6e21`, `0116cbb`, `a3c5512`, `d37b181`,
`b03e77b`, `c0dd68e` — see **`ARCHITECTURE_REPORT.md`** for the data-driven
learning architecture, personalized dataset assistant, held-out before/after
evaluation, current latency/memory trade-offs and evidence in
`evidence/architecture/` (baseline evaluation: `evidence/intelligence_baseline/`).
All findings are fixed and re-tested, except the platform limits listed in
`FINAL_REPORT.md`.

**Universal language phase (latest):** see `RESEARCH.md` for the literature
review and method comparisons; `UNIVERSAL_REPORT.md` for the language-agnostic
architecture, multilingual evaluation, corpus-quality experiments, regression
evidence and limitations; raw results in `evidence/universal/` and trimmed
Tatoeba-derived corpora with hashes in `data/multilingual/`. English is the only
bundled/default language; the legacy French base dictionary lives only in
`tests/fixtures/base_fr.db` for historical regression tests.

## Reproduce everything

```bash
cd /workspace/linuxboard
source /workspace/linuxboard_env.sh      # private user sysroot (no root needed)

# 133 unit + adapter tests (current architecture phase; 125 historical UX phase)
/usr/bin/python3 -m unittest discover -s tests -v

# Functional suites (each needs a display; prefix xvfb-run in headless shells)
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py   # 127 checks (incl. dataset assistant)
/usr/bin/python3 tests/e2e/cli_functional.py                                          # 30 checks
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/panel_functional.py  # 10 checks
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py   # 11 checks
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py  # 9 checks

# Self-contained real desktop E2E: Xvfb + openbox + D-Bus + IBus daemon with
# real GTK panel + LinuxBoard engine + real GTK4 IBus client + xdotool typing.
bash tests/e2e/run_e2e.sh                                                             # 40 checks
LINUXBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh                                      # 40 checks at 1 ms key delay

# Installer lifecycle in a throwaway prefix
bash scripts/install.sh --prefix /tmp/gb_install_final && /tmp/gb_install_final/bin/linuxboard doctor
bash scripts/uninstall.sh --prefix /tmp/gb_install_final

# Benchmarks / stress / probes
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py 20
/usr/bin/python3 audit/scripts/bench_forget.py 20
/usr/bin/python3 audit/scripts/stress_typing_memory.py
/usr/bin/python3 audit/scripts/probe_import_scaling.py 2.0
/usr/bin/python3 audit/scripts/probe_import_scaling.py 6.0

# Baseline probes (kept for before/after comparison)
# - config fuzz, feature toggles, key release, X11 no-WM, apps frame:
#   logs in audit/evidence/baseline/; probe feature toggles via CLI in a temp
#   LINUXBOARD_HOME (the baseline commit 6d6dfd0 reproduces the crashes).
git worktree add /tmp/linuxboard-baseline 6d6dfd0
```

## Files

* `REQUIREMENTS_CHECKLIST.md` — every requirement ID from the specification,
  baseline vs final status, evidence pointer.
* `FINDINGS.md` — F-01…F-45 with severity, reproduction evidence, fix commit
  and regression test (includes F-32…F-45 from the UX audit).
* `FINAL_REPORT.md` — concise final report: before/after metrics, changes,
  tests, limitations.
* `scripts/` — benchmark, stress and scaling scripts used for the numbers.
* `evidence/baseline/` — logs captured on commit `6d6dfd0` before fixes.
* `evidence/final/` — logs captured on the final code, including real
  screenshots in `evidence/final/screenshots/` and `install.log`.

## Commit trail (baseline → final)

```
19e8628 ux: learn and contextualise quoted words without their outer apostrophes
52a3b11 test(e2e): wait for preedit clear in rapid typing; allow delay override (1 ms passes)
0cc3beb ux: exit in-place edit mode cleanly on unhandled keys
ea6d100 ux: treat closing brackets/quotes after a full stop as sentence start
3eecd5a ux: avoid relearning a committed word when only its trailing space is restored
1feeabd ux(gui): remove duplicate settings and clarify completion labels
8f410f0 ux: keep sentence context local to its sentence and stay quiet at blank starts
2cc9942 ux: sentence-start capitalization after opening quotes; disable irrelevant suffix colour picker
f4adf0e ux: protect valid French words from silent accent changes; capitalize English pronoun I
c17d110 ux: autocorrect accented French elisions and keep auto-capitalization display-only
096cc5d ux: edit committed words in place with native DeleteSurroundingText suggestions
fd752a4 ux: never auto-accept a completion that is not shown inline; invalidate cache on visibility toggles
8f5bba2 ux: pass numeric, phone, URL and email fields through untouched
a2d169a docs: clarify ledger payload scope and RSS characterization
5984bc1 fix(scripts): honour --prefix in uninstall.sh; verify install lifecycle
8b9e316 docs(audit): close findings, update requirements checklist and final report
1c1a452 fix(gui): reflect custom retention values; document audit-verified behaviour and evidence
46a476b test(e2e): verify direct-click password isolation and live panel hot-reload
7192041 security: discard in-progress preedit on focus-out/sensitive fields instead of leaking it into the next widget
e48a090 fix(ibus): close custom overlay before switching to native lookup; add adapter tests
d13e5e0 fix(config): normalize and validate shortcut specs, falling back safely
5120325 fix(cli): list blocked words in search; clean CLI errors; add CLI functional suite
6fc2e26 fix(gui): suppress combo signal during language rebuild; expand full-control checks
2f4936f refactor: settings cache keyed by inode; remove unused imports
b740877 refactor: remove dead helpers, imports and unused attributes
626bfd3 perf(store): rollback through temp-table joins, avoiding per-chunk scans
c4a63d7 perf(importer): bound rare n-gram and association explosion per batch
c616746 security: keep personal model, config dirs and exports owner-only
5c4c329 fix(apps): correct X11 ctypes signatures and resolve reparented WM frames
fb64ed0 fix(importer): roll back partial data on any failure; restore cache size
ffbf48a perf(tray): cache settings by mtime instead of parsing JSON every poll
d4c3854 fix(panel): apply size changes live and release CSS on close
22389f4 fix(gui): correct dataset dates, dictionary validation, cancel state and external refresh
b337d81 fix(ibus): swallow only releases of consumed keys; ignore post-key reset re-render
481a2d1 perf(base): prepare lookup indexes during idle prewarm; close base connections
3ab3edf fix(engine): honour predictions-after-space setting and fix sentence length tracking
5488787 fix(prediction): honour candidate depth, independent correction toggles, weighted totals
5c33d87 fix(cli): accurate forget summary, validated durations, learned sort
2936de2 fix(store): exact aggregate rollback, language filters, case-normalised word API
87cfdd9 fix(config): make settings validation total and type-safe
7e5b284 test: add rapid typing stress scenario to real E2E suite
6362128 audit: capture baseline tests, benchmarks, checklist and findings
```

## Environment note

This container has no root and no system GTK/IBus; dependencies are unpacked
into `/workspace/linuxboard_sysroot` by `fetch_sysroot.py` and selected via
`env.sh` (GTK 4.18.6, libadwaita 1.7.6, IBus 1.5.32, PyGObject 3.50.0). On a
normal desktop the distribution packages listed in `README.md` are enough.
