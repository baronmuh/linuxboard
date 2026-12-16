# Engineering audit — evidence and reproduction

Baseline commit: `6d6dfd0` ("baseline: initial Gboard for Linux implementation").
Final state: see `git log --oneline`; all findings are fixed and re-tested,
except the platform limits listed in `FINAL_REPORT.md`.

## Reproduce everything

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh      # private user sysroot (no root needed)

# 104 unit + adapter tests
/usr/bin/python3 -m unittest discover -s tests -v

# Functional suites (each needs a display; prefix xvfb-run in headless shells)
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py   # 116 checks
/usr/bin/python3 tests/e2e/cli_functional.py                                          # 30 checks
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/panel_functional.py  # 10 checks
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py   # 11 checks
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py  # 9 checks

# Self-contained real desktop E2E: Xvfb + openbox + D-Bus + IBus daemon with
# real GTK panel + Gboard engine + real GTK4 IBus client + xdotool typing.
bash tests/e2e/run_e2e.sh                                                             # 33 checks

# Installer lifecycle in a throwaway prefix
bash scripts/install.sh --prefix /tmp/gb_install_final && /tmp/gb_install_final/bin/gboard doctor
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
#   GBOARD_HOME (the baseline commit 6d6dfd0 reproduces the crashes).
git worktree add /tmp/gboard-baseline 6d6dfd0
```

## Files

* `REQUIREMENTS_CHECKLIST.md` — every requirement ID from the specification,
  baseline vs final status, evidence pointer.
* `FINDINGS.md` — F-01…F-30 with severity, reproduction evidence, fix commit
  and regression test.
* `FINAL_REPORT.md` — concise final report: before/after metrics, changes,
  tests, limitations.
* `scripts/` — benchmark, stress and scaling scripts used for the numbers.
* `evidence/baseline/` — logs captured on commit `6d6dfd0` before fixes.
* `evidence/final/` — logs captured on the final code, including real
  screenshots in `evidence/final/screenshots/` and `install.log`.

## Commit trail (baseline → final)

```
87cfdd9 fix(config): make settings validation total and type-safe
2936de2 fix(store): exact aggregate rollback, language filters, case-normalised word API
5c33d87 fix(cli): accurate forget summary, validated durations, learned sort
5488787 fix(prediction): honour candidate depth, independent correction toggles, weighted totals
3ab3edf fix(engine): honour predictions-after-space setting and fix sentence length tracking
481a2d1 perf(base): prepare lookup indexes during idle prewarm; close base connections
b337d81 fix(ibus): swallow only releases of consumed keys; ignore post-key reset re-render
22389f4 fix(gui): correct dataset dates, dictionary validation, cancel state and external refresh
d4c3854 fix(panel): apply size changes live and release CSS on close
ffbf48a perf(tray): cache settings by mtime instead of parsing JSON every poll
fb64ed0 fix(importer): roll back partial data on any failure; restore cache size
5c4c329 fix(apps): correct X11 ctypes signatures and resolve reparented WM frames
c616746 security: keep personal model, config dirs and exports owner-only
c4a63d7 perf(importer): bound rare n-gram and association explosion per batch
626bfd3 perf(store): rollback through temp-table joins, avoiding per-chunk scans
b740877 refactor: remove dead helpers, imports and unused attributes
2f4936f refactor: settings cache keyed by inode; remove unused imports
6fc2e26 fix(gui): suppress combo signal during language rebuild; expand full-control checks
5120325 fix(cli): list blocked words in search; clean CLI errors; add CLI functional suite
d13e5e0 fix(config): normalize and validate shortcut specs, falling back safely
e48a090 fix(ibus): close custom overlay before switching to native lookup; add adapter tests
7192041 security: discard in-progress preedit on focus-out/sensitive fields instead of leaking it into the next widget
46a476b test(e2e): verify direct-click password isolation and live panel hot-reload
1c1a452 fix(gui): reflect custom retention values; document audit-verified behaviour and evidence
```

## Environment note

This container has no root and no system GTK/IBus; dependencies are unpacked
into `/workspace/gboard/build/sysroot` by `fetch_sysroot.py` and selected via
`env.sh` (GTK 4.18.6, libadwaita 1.7.6, IBus 1.5.32, PyGObject 3.50.0). On a
normal desktop the distribution packages listed in `README.md` are enough.
