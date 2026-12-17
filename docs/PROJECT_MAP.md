# Project map

Use this table to load only the files needed for a task.

| Feature / task | Runtime files | Primary tests | Spec / contract |
|---|---|---|---|
| Settings load/validate/atomic write | `config.py`, `paths.py`, `hotkeys.py` | `tests/test_support.py` (`ConfigTests`, `HotkeyTests`) | `SPEC.md` §6, `CONTRACTS.md` §1 |
| Base model loading / optional empty base | `base.py`, `tokenizer.py`, `paths.py` | `tests/test_engine.py` (`LanguageTests`), `tests/test_support.py` (`StatisticalBaseModelTests`) | `SPEC.md` §2/4, `CONTRACTS.md` §4 |
| Personal store, ledger, exact rollback, transfer | `store.py` facade, `storage/{core,queries,ledger,languages,datasets,common}.py`, `paths.py`, `tokenizer.py` | `tests/test_engine.py` (`ForgetAndImportTests`, `LearningPrivacyTests`), `tests/test_support.py` | `SPEC.md` §3, `CONTRACTS.md` §2 |
| Unicode tokenizer / grapheme / modes | `tokenizer.py` | `tests/test_support.py` (`UniversalLanguageTests`), `audit/scripts/capture_baseline_snapshot.py` | `SPEC.md` §4, `CONTRACTS.md` §3 |
| Prediction / completion / next word / correction | `prediction.py` facade, `model/{core,language,statistics,completion,correction,common}.py`, `base.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (`CompletionAndSpaceTests`, `AutocorrectTests`, `LanguageTests`) | `SPEC.md` §2, `CONTRACTS.md` §5 |
| Typing state machine / keyboard behavior | `engine.py`, `prediction.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (all classes), `tests/test_ibus_adapter.py` | `SPEC.md` §2, `CONTRACTS.md` §6 |
| IBus adapter / key routing / preedit / panel | `ibus_engine.py`, `engine.py`, `panel.py`, `config.py`, `apps.py` | `tests/test_ibus_adapter.py`, `tests/e2e/panel_functional.py`, `tests/e2e/run_e2e.py` | `SPEC.md` §2/6, `CONTRACTS.md` §10 |
| `.txt` import / streaming / cancellation / profile | `importer.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (`ForgetAndImportTests`), `tests/test_support.py` (`ImportSafetyTests`), `tests/bench_import.py` | `SPEC.md` §4, `CONTRACTS.md` §7 |
| Language manager (GUI/CLI/store) | `store.py`/`storage/languages.py`, `config.py`, `cli.py`, `gui.py`/`ui/gui/assistant.py`, `dataset_prompt.py` | `tests/test_support.py` (`UniversalLanguageTests`), `tests/e2e/gui_functional.py`, `tests/e2e/cli_functional.py` | `SPEC.md` §4/6, `CONTRACTS.md` §2/8/10 |
| Dataset-generation assistant | `dataset_prompt.py`, `ui/gui/training.py` | `tests/test_dataset_prompt.py`, `tests/e2e/gui_functional.py` | `SPEC.md` §5, `CONTRACTS.md` §9 |
| CLI companion | `cli.py`, `config.py`, `paths.py`, `store.py`, `importer.py` | `tests/test_support.py` (`CliAndAutostartTests`), `tests/e2e/cli_functional.py` | `CONTRACTS.md` §8 |
| GTK4 configuration app | `gui.py` facade, `ui/gui/*`, `config.py`, `store.py`, `dataset_prompt.py`, `hotkeys.py`, `paths.py`, `cli.py` | `tests/e2e/gui_functional.py` | `SPEC.md` §6, `CONTRACTS.md` §10 |
| System tray / autostart | `tray.py`, `cli.py`, `config.py`, `paths.py` | `tests/e2e/tray_functional.py`, `tests/test_support.py` | `CONTRACTS.md` §8/10 |
| App exclusion / X11 focus | `apps.py`, `ibus_engine.py`, `config.py` | `tests/test_support.py` (`ExclusionRuleTests`), `tests/e2e/apps_functional.py` | `SPEC.md` §2/6 |
| Extension points / panel look | `panel.py`, `gui.py`, `config.py`, `ibus_engine.py` | `tests/e2e/panel_functional.py`, `tests/e2e/gui_functional.py` | `SPEC.md` §6, `CONTRACTS.md` §10 |
| Evaluation/experiments | `audit/scripts/*`, `tests/bench_import.py`, `audit/data/*` | script outputs in `audit/evidence/*` | `RESEARCH.md`, `UNIVERSAL_REPORT.md` |
| Baseline / differential verification | `audit/scripts/capture_baseline_snapshot.py`, `audit/evidence/restructure/baseline/*` | `tests/test_contracts.py` | `STATUS.md` |

## Entry points

- IBus engine: `scripts/gboard-engine-run` → `python -m gboard_linux.ibus_engine`.
- CLI: `python -m gboard_linux.cli` / `python -m gboard_linux` → `cli.main`.
- Config app: `python -m gboard_linux.gui` or `gboard gui [--page ...]`.
- Tray: `gboard tray` / `python -m gboard_linux.tray`.
- Install/uninstall: `scripts/install.sh`, `scripts/uninstall.sh`; base model build: `scripts/build_base_model.py`.

## Agent protocol

The permanent protocol requested in `AGENTS.md` is pending platform approval to write that protected file. Until approved, follow the workflow and rules recorded in this map plus `SPEC.md`, `CONTRACTS.md`, `STATUS.md`.
