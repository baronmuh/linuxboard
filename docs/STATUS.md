# Project status

Updated after baseline capture (baseline commit `b3bbfb3`, baseline evidence commit `7ffa344`).

## Verified baseline state

| Check | Result | Evidence |
|---|---|---|
| Unit + adapter tests | 143 passed, 0 failed, 0 skipped | `audit/evidence/restructure/baseline/unittest.log` |
| CLI functional | 30/30 | `baseline/cli_functional.log` |
| GUI functional | 133/133 | `baseline/gui_functional.log` |
| X11 panel / tray / focused apps | 10/10, 11/11, 9/9 | baseline logs |
| Real GTK4 + IBus E2E | 40/40 at 2 ms; 40/40 at 1 ms | `baseline/e2e*.log` |
| Cold start / typing / RSS | 51.6 ms; median 0.257 ms, p95 1.795 ms, p99 2.146 ms; 97.7 MB | `baseline/bench_prediction.txt` |
| Import / forget | 274,620 tok/s (8 MB/3.76 s), DB 0.5 MB, RSS 22 MB; forget 0.06 s | `baseline/bench_import.log`, `bench_forget.log` |
| Contract/golden snapshots | API, CLI parser, defaults, schema v5, tokenizer/engine goldens, errors | `baseline/*.json`, `VERIFICATION.md` |
| Universal language evidence | 14 languages import-only, research/experiments | `audit/UNIVERSAL_REPORT.md`, `audit/RESEARCH.md`, `audit/evidence/universal/` |

Code is identical to universal final code commit `13d2665`; commits `1f53f5b`/`b3bbfb3` are documentation/evidence only.

## Completed in restructure mission so far

- Audit and baseline captured (`audit/evidence/restructure/baseline/`), baseline script `audit/scripts/capture_baseline_snapshot.py`.
- P1: living specs/architecture/contracts/project map/decisions/status in `docs/`; historical audit reports marked superseded; `README.md` trimmed; contract tests `tests/test_contracts.py` (7 tests) and differential comparator added.
- P2: dead imports/constants and non-essential comments/docstrings removed (`59ef83c`); full tests + E2E preserved.
- P3: `gui.py` split into `ui/gui/` page mixins behind `gui.py` facade (`d71007d`).
- P4: `store.py` split into `storage/` mixins behind `store.py` facade (`2bc388a`), with local-import fix (`61ee025`).
- P5: `prediction.py` split into `model/` mixins behind `prediction.py` facade (`6ba4a03`).
- Pending approval: protected `AGENTS.md` write was blocked by the host approval timeout; must be explicitly approved before writing.

## Backlog (ordered)

1. Obtain explicit approval for protected `AGENTS.md` and write it.
2. P6a done: `autostart_apply` extracted to `gboard_linux/autostart.py`, removing the `cli ↔ gui` import cycle while preserving `cli.autostart_apply` signature.
3. P6b pending approval: CLI package split, `pyproject.toml`/console entry point, and tracking decision for `data/raw` (13 MB) and `tests/fixtures/base_fr.db` (4.6 MB).
4. Run final full regression (unit, all functional/E2E, benchmarks, universal quick/evidence as needed), baseline differential, record logs under `audit/evidence/restructure/final/`, and write `audit/evidence/restructure/REPORT.md`.

## Known limitations / unverified (pre-existing)

- No ICU dictionary segmentation for space-free scripts; grapheme-level next-token prediction instead.
- Small-corpus accuracy (Korean/Turkish/Hindi) modest; scaling improves top-1/top-5 but morphology remains future work.
- RTL overlay visual layout not inspected in container (logical order/tokenizer tested); Wayland native lookup, Qt/Electron/browser/editor clients not E2E tested.
- Continuous scripts have no retroactive word autocorrection.
- Live third-party AI compliance with the dataset prompt cannot be executed offline; prompt properties validated by corpus-quality experiment.
- Line coverage/static typing/lint tools are not configured in the repo; baseline tests are behavioral, not exhaustive proof.
- Large corpora `data/raw` and legacy fixture remain tracked; packaging/install behavior unchanged until approved.

## Non-regression gate for every change

```bash
/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 800x600x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
/usr/bin/python3 audit/scripts/capture_baseline_snapshot.py --out /tmp/gbo-current --compare audit/evidence/restructure/baseline
```

Performance benchmark comparison against `audit/evidence/restructure/baseline/bench_*.log` is required when touching prediction, tokenizer, store or importer hot paths.
