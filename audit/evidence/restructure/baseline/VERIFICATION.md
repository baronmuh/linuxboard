# Pre-restructure baseline

- Repository state: `b3bbfb38e0fed383cc9a7c898b1b2569882e68a7` (`b3bbfb3`), clean working tree before baseline creation.
- Runtime/test/script code is byte-identical to code commit `13d2665` (`git diff --stat 13d2665..b3bbfb3 -- gboard_linux tests scripts data` is empty; commits between are documentation/evidence only).
- Full tracked-file hashes at capture time: `manifest.json` (200 files).

## Characterization snapshots (`capture_baseline_snapshot.py`)

| Artifact | Contents |
|---|---|
| `api_snapshot.json` | AST-extracted public functions/classes/methods and signatures for every `gboard_linux` module |
| `cli_parser.json` | Complete argparse command/option/default/choices tree |
| `config_defaults.json` | Canonical `config.DEFAULTS` |
| `schema_snapshot.json` | SQLite schema version, tables/columns/constraints, indexes, pragmas |
| `tokenizer_golden.json` | Golden tokenizer/grapheme/fold/compact/split outputs for 9 Unicode scripts + continuous detection vectors |
| `engine_golden.json` | Deterministic import-only prediction, typing, continuous-script, mixed-language and exact-rollback outputs |
| `error_contracts.json` | Invalid-language/missing-file exception types/messages and `normalize_lang_code` behavior |

## Tests run on the baseline (fresh logs)

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh
/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
GBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh
/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py
```

Results: unit **143/143**, CLI 30/30, GUI 133/133, panel 10/10, tray 11/11, focused apps 9/9, real E2E **40/40 at 2 ms and 40/40 at 1 ms**.

Benchmarks: cold start 51.6 ms; all typing events median 0.257 ms, p95 1.795 ms, p99 2.146 ms, max 2.307 ms; peak RSS 97.7 MB; import 1,033,393 tokens in 3.76 s = 274,620 tok/s, DB 0.5 MB, importer RSS 22 MB; live probes median 0.03 ms/p95 0.08 ms; forget 300 s in 0.06 s (161 events/103,738 deltas), old `hello` retained, imported word rolled back to 0.

## Known baseline (pre-existing) limits

See `audit/UNIVERSAL_REPORT.md` §4 and `audit/FINAL_REPORT.md`: no dictionary segmentation for space-free scripts, modest small-corpus accuracy for Korean/Turkish/Hindi, RTL overlay not visually inspected, continuous scripts have no retroactive word autocorrection, third-party AI prompt compliance not executable offline; Wayland/Qt/Electron/tray integration limits from earlier phases.
