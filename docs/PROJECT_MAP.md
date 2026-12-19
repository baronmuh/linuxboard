# Project map

Use this table to load only the files needed for a task.

| Feature / task | Runtime files | Primary tests | Spec / contract |
|---|---|---|---|
| Settings load/validate/atomic write, legacy migration | `config.py`, `paths.py`, `migration.py`, `hotkeys.py` | `tests/test_support.py` (`ConfigTests`, `HotkeyTests`) | `SPEC.md` §6, `CONTRACTS.md` §1 |
| Base model loading / optional empty base | `base.py`, `tokenizer.py`, `paths.py` | `tests/test_engine.py` (`LanguageTests`), `tests/test_support.py` (`StatisticalBaseModelTests`) | `SPEC.md` §2/4, `CONTRACTS.md` §4 |
| Personal store, ledger, exact rollback, transfer | `store.py` facade, `storage/{core,queries,ledger,languages,datasets,lexicon,common}.py`, `paths.py`, `tokenizer.py` | `tests/test_engine.py` (`ForgetAndImportTests`, `LearningPrivacyTests`), `tests/test_support.py`, `tests/test_cache_consistency.py` | `SPEC.md` §3, `CONTRACTS.md` §2 |
| Unicode tokenizer / grapheme / modes | `tokenizer.py` | `tests/test_support.py` (`UniversalLanguageTests`), `tests/contract_snapshot_helpers.py` | `SPEC.md` §4, `CONTRACTS.md` §3 |
| Rejected autocorrection feedback | `engine.py`, `model/correction.py`, `storage/{queries,ledger,common,datasets}.py` | `tests/test_engine.py` (`RejectedCorrectionTests`) | `SPEC.md` §2/3, `CONTRACTS.md` §2/6, `DECISIONS.md` ADR-010 |
| Prediction / completion / next word / correction | `prediction.py` facade, `model/{core,language,statistics,completion,correction,common}.py`, `base.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (`CompletionAndSpaceTests`, `AutocorrectTests`, `LanguageTests`), `tests/test_cache_consistency.py`, `tests/test_lexicon.py` | `SPEC.md` §2, `CONTRACTS.md` §5 |
| Typing state machine / keyboard behavior | `engine.py`, `prediction.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (all classes), `tests/test_ibus_adapter.py` | `SPEC.md` §2, `CONTRACTS.md` §6 |
| IBus adapter / key routing / preedit / panel | `ibus_engine.py`, `engine.py`, `panel.py`, `config.py`, `apps.py` | `tests/test_ibus_adapter.py`, `tests/e2e/panel_functional.py`, `tests/e2e/run_e2e.py` | `SPEC.md` §2/6, `CONTRACTS.md` §10 |
| `.txt` import / streaming / cancellation / profile | `importer.py`, `store.py`, `tokenizer.py` | `tests/test_engine.py` (`ForgetAndImportTests`), `tests/test_support.py` (`ImportSafetyTests`), `tests/bench_import.py` | `SPEC.md` §4, `CONTRACTS.md` §7 |
| Language manager (GUI/CLI/store) | `store.py`/`storage/languages.py`, `config.py`, `cli.py`, `gui.py`/`ui/gui/assistant.py`, `dataset_prompt.py` | `tests/test_support.py` (`UniversalLanguageTests`), `tests/e2e/gui_functional.py`, `tests/e2e/cli_functional.py` | `SPEC.md` §4/6, `CONTRACTS.md` §2/8/10 |
| Dataset-generation assistant | `dataset_prompt.py`, `ui/gui/training.py` | `tests/test_dataset_prompt.py`, `tests/e2e/gui_functional.py` | `SPEC.md` §5, `CONTRACTS.md` §9 |
| CLI companion | `cli.py`, `config.py`, `paths.py`, `store.py`, `importer.py` | `tests/test_support.py` (`CliAndAutostartTests`), `tests/e2e/cli_functional.py` | `CONTRACTS.md` §8 |
| GTK4 configuration app | `gui.py` facade, `ui/gui/*`, `config.py`, `store.py`, `dataset_prompt.py`, `hotkeys.py`, `paths.py`, `cli.py` | `tests/e2e/gui_functional.py` | `SPEC.md` §6, `CONTRACTS.md` §10 |
| System tray / autostart | `tray.py`, `cli.py`, `config.py`, `paths.py` | `tests/e2e/tray_functional.py`, `tests/test_support.py` | `CONTRACTS.md` §8/10 |
| App exclusion / native OS interfaces / X11 focus | `apps.py`, `ibus_engine.py`, `config.py`, `ui/gui/applications.py` | `tests/test_support.py` (`ExclusionRuleTests`), `tests/e2e/apps_functional.py` | `SPEC.md` §2/6 |
| Extension points / panel look | `panel.py`, `gui.py`, `config.py`, `ibus_engine.py` | `tests/e2e/panel_functional.py`, `tests/e2e/gui_functional.py` | `SPEC.md` §6, `CONTRACTS.md` §10 |
| Import performance benchmark | `tests/bench_import.py` | `tests/bench_import.py` | `STATUS.md` |
| GitHub updater (GUI/CLI) | `update.py`, `ui/gui/update.py`, `cli.py`, `scripts/build_release.py`, `__init__.py` | `tests/test_update.py`, `tests/e2e/gui_functional.py` | `SPEC.md` §6, `CONTRACTS.md` §8/10, `DECISIONS.md` ADR-013 |
| Install / migration / uninstall | `scripts/install.sh`, `scripts/uninstall.sh`, `migration.py`, `paths.py`, `autostart.py` | `tests/test_migration.py`, `tests/test_update.py` | `SPEC.md` §6, `CONTRACTS.md` §1/11, `DECISIONS.md` ADR-012 |
| Baseline / differential verification | `tests/contract_snapshot_helpers.py`, `tests/fixtures/contracts/*` | `tests/test_contracts.py` | `STATUS.md` |

## Entry points

- IBus engine: `scripts/linuxboard-engine-run` → `python -m linuxboard.ibus_engine`.
- CLI: `python -m linuxboard.cli` / `python -m linuxboard` → `cli.main`.
- Config app: `python -m linuxboard.gui` or `linuxboard gui [--page ...]`.
- Tray: `linuxboard tray` / `python -m linuxboard.tray`.
- Install/uninstall/migration: `scripts/install.sh`, `scripts/uninstall.sh`, `python -m linuxboard.migration`; release build: `scripts/build_release.py`; base model build: `scripts/build_base_model.py`.

## Agent protocol

Follow [`AGENTS.md`](../AGENTS.md) (workflow, permanent rules, commands, escalation), then this map and `SPEC.md`, `CONTRACTS.md`, `STATUS.md`.
