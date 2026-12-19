# Component contracts

Public contracts below are verified for LinuxBoard. Golden fixtures live in `tests/fixtures/contracts/` and are checked by `tests/test_contracts.py`.

## 1. Configuration (`linuxboard/config.py`)

- Public: `DEFAULTS`, `normalize_lang_code(str) -> str|None`, `validate(raw) -> dict`, `load_settings(path=None) -> dict`, `save_settings(settings, path=None) -> dict`, `update_settings(mutator) -> dict`, `get_dotted`, `set_dotted`, `SettingsCache`.
- `DEFAULTS` exact values: `config_defaults.json` in baseline (version 2, `enabled=true`, `private_mode=false`, `start_at_login=false`, `languages=["en"]`, `primary_language="en"`, assistance toggles true, `auto_capitalize=false`, `max_suggestions=5`, `autocorrect_threshold=0.72`, panel/learning/exclusions/shortcuts/advanced/tray sections).
- Validation: non-dict raw → defaults; unknown top-level keys preserved; bools accept `true/1/yes/on` and `false/0/no/off/""` (case-insensitive), invalid values fall back; `languages` normalized/deduplicated lowercase hyphen, fallback `["en"]`; `primary_language` must be enabled; numeric bounds: max_suggestions 1–5, threshold .05–.99, history_days 0–36500, import_weight 0–10, base_weight 0–100, personal_boost 0–20, half-life .5–365, min_word_length 1–6, max_candidates 8–400, min_confidence 0–1; panel enums/hex color fallback; shortcuts normalized via `hotkeys.normalize`, invalid fallback default; exclusions apps string→list, trimmed/deduped; `native_interfaces` bool default true; `native_overrides` list trimmed/deduped; unknown section keys preserved when dict.
- Persistence: JSON UTF-8 atomic temp file + fsync + replace; lock via `fcntl`; unreadable/invalid settings → defaults.

## 2. Storage (`linuxboard/store.py`)

- Public class `PersonalStore(path=None, create=True)`; attributes `.path`, `.con`; all public methods in `api_snapshot.json` must keep signatures/return contracts.
- Schema v6; table columns and indexes exactly `schema_snapshot.json` (tables: meta, words, ngrams, assoc, corrections, correction_rejections, blocked, manual_words, events, datasets, style, languages). Legacy v5 databases upgrade additively.
- `encode_payload(dict)->bytes` (`0x00`+JSON or `0x01`+zlib); `decode_payload(bytes)->dict`; `merge_payload(dst,src)` sums deltas; `finalize_payload(dict)` emits compact lists for `n/a/c/r` and dict for `w/s/k`. `r:[[wrong,right,count]]` records deliberate auto-correction rejections and reverses exactly with forget/delete; public queries `deliberate_correction_rejections_batch(lang,wrong,rights)` and `deliberate_rejection_for_wrong(langs,wrong)`.
- Event row: `ts, lang, source ('typing'|'import'|'correction'...), session, dataset_id, updated_at, payload`. All count deltas positive in payload; style key deltas; `k` casing counts; events exact rollback.
- `record_event` updates materialized counters + event row in one immediate transaction; `apply_typing_update` wraps same for typing; `forget_recent(seconds=None, since_ts=None)` returns removed counts and refreshes `last_used`; `remove_dataset(id, progress=None)` removes the dataset and reverses only its recorded contributions, retaining counts from pruned unrelated events; `reset_learning(keep_manual=True, keep_blocked=True)`; `prune_history(days, now=None)`.
- Language metadata: `ensure_language(lang, name='', script='', direction='auto', continuous=-1, notes='')`, `update_language`, `language_meta`, `language_profile()` → `{meta fields..., mode, stats}`; `language_mode` returns `"word"` or `"continuous"` from override or style stats; `delete_language(lang)` removes words/ngrams/assoc/corrections/blocked/manual/style/events/datasets/languages for only that language and returns counts.
- Datasets: `create_dataset(name,path,lang)->id`, `finish_dataset(id,bytes,tokens,words,ngrams,status='done',error=None)`, `list_datasets()`, `remove_dataset(id,progress)`.
- Transfer: `export_to(dest)` consistent SQLite backup copy; `import_from(source)` stages, migrates and validates the SQLite copy before atomically restoring it and returning its summary; self-import/export is rejected; `checkpoint()`; `summary(lang=None)` fields `words, ngrams, assoc, typing_events, import_events, manual_words, blocked_words, languages, ...` (see golden `engine_golden.json` summary).
- Permissions: personal dir 0700, db/settings/temp files 0600 where applicable.

## 3. Tokenizer (`linuxboard/tokenizer.py`)

- Pure functions; signatures in `api_snapshot.json`; outputs golden `tokenizer_golden.json` (graphemes, word/continuous tokenization `(unit, was_capitalized)`, split_words_prefix `(words, ends_space)`, trailing_token_len, last_token, fold_key, compact_key, normalize_text, detect_continuous).
- Max token length 64; NFC; apostrophe/hyphen normalization; sentence/boundary punctuation sets exported as `SENTENCE_END`, `BOUNDARY_PUNCT`, `OPENING_PUNCT`, `CLOSING_PUNCT`, `CONNECTORS`, plus `is_letter/is_mark/is_cased/is_digit/is_connector`.

## 4. Base model (`linuxboard/base.py`)

- `BaseModel(path)` read-only SQLite with methods `prepare`, `words`, `word_info`, `is_word`, `unigram`, `unigram_total`, `top_words`, `prefix`, `ngram`, `ngram_context`, `top_ngrams`, `assoc`, `char_stats`, `spelling_logprob`, `alphabet`, `alias_variants`, `word_case_stats`, `close` (exact signatures in API snapshot).
- `EmptyBaseModel` implements zero/empty equivalents so every language works without a base file.

## 5. Prediction (`linuxboard/prediction.py`)

- `PredictionEngine(store, base_dir=None)`; public methods `base(lang)`, `is_continuous(lang)`, `language_mode(lang)`, `close`, `invalidate`, `sync(settings)`, `canonical`, `display_word`, `has_accent`, `context_lang`, `guess_lang`, `completions(buffer, langs, settings, limit=8, context=None)`, `typed_word_score`, `typed_is_real_word`, `next_words(context, langs, settings, sentence_start=False, limit=5, primary=None)`, `corrections(buffer, context, langs, settings, limit=5)`, `suggest(buffer, context, sentence_start, settings)`, `accept_autocorrect(active, settings)`.
- Candidate dict fields consumed by engine/panel/tests include `word`, `kind` (`completion|correction|accent|...`), `score`, `confidence`, active completion/correction objects with `word`. `suggest` returns `{candidates, active_completion, active_correction, ...}` (see tests).
- Deterministic golden scenario: `engine_golden.json` (`completions_dev`, `next_words_we_develop`, `corrections_recieve`, `guess_lang_ar/zh`).

## 6. Typing state machine (`linuxboard/engine.py`)

- `TypingSession(store, settings, predict=None, primary=None, now_fn=None)`; methods in API snapshot.
- Result shape `{"consume": bool, "commit": str|None, "ui": {...}}`; `ui()` keys `active, preedit, preedit_visible, suffix_len, candidates, lookup_visible, selection, selected, buffer, context, sentence_start, editing_word`.
- Deterministic typing golden: `engine_golden.json` (`typing_en`, `typing_zh`); settings gate methods `update_settings`, `set_content_type(purpose, hint, private_hint)`, `set_app_excluded`, `deactivate`, `discard`, `reset`, `focus_out`; adapters rely on `take_abandon_commit()`.

## 7. Importer (`linuxboard/importer.py`)

- `import_text_file(path, lang, store=None, progress=None, cancel_event=None, batch_tokens=16000, dataset_name=None, timestamp=None) -> {dataset_id,name,lang,bytes,tokens,batches,seconds,tokens_per_second}`; `ImportCancelled` exception; missing file → `FileNotFoundError(path)`; invalid language code → `ValueError("invalid language code: '...'")` (verified `error_contracts.json`).
- Progress callback dict keys `bytes,total,tokens,batch,stage,dataset`; stages `importing`,`done`.
- Import failure/cancel removes dataset and reverses partial events (exact rollback).

## 8. CLI (`linuxboard/cli.py`)

- `build_parser() -> argparse.ArgumentParser`; exact command/option/default tree in `cli_parser.json`.
- `main(argv=None) -> int`; helpers `autostart_apply(enabled)->Path`, `set_enabled/toggle_enabled/set_private/toggle_private`; command handlers `cmd_*` listed in API snapshot.
- Added `update check|install` (hidden test feed/root options); expected error codes: parser usage errors 2; `cmd_import` invalid/missing file 2; `cmd_language add/set/remove` invalid code 2; `update` failures return 1; success 0. Human-readable output strings are user contract but not snapshotted except tests.
- Autostart entry path `paths.autostart_path()` (`$XDG_CONFIG_HOME/autostart/linuxboard.desktop` fallback), contents supported by tests.

## 9. Dataset prompt (`linuxboard/dataset_prompt.py`)

- `build_prompt(...)` signature in API snapshot; `prompt_summary(lang,target_words,name='')`; `size_details(words)->(kb,tokens)`; constants `LANGUAGE_NAMES`, `SIZE_PRESETS`; tests in `tests/test_dataset_prompt.py` assert key phrases and adaptive/Arabic/Chinese/Swahili behavior.

## 10. Adapters and UI

- `ibus_engine.LinuxBoardEngine` methods in API snapshot; `purpose_name`, `main`; no synthetic input/clipboard. Native detection via `apps.FocusedAppMonitor.context`, `apps.x11_interface_info`, `session_is_locked`, `native_interface_reason`; `app_excluded(settings, ids, interface=None)`.
- `panel.SuggestionPanel` methods `show/update/hide/...` per snapshot; `tray.Tray` methods; `apps.FocusedAppMonitor/x11_active_window/x11_window_apps/x11_interface_info/app_excluded`; `hotkeys.parse/normalize/matches`; Updates page mixin `ui/gui/update.py`; update module `linuxboard/update.py` (`check_for_update`, `download_and_install`, `update_from_feed`, `recover_interrupted_update`).
- `gui.ConfigWindow` public attributes/methods used by `tests/e2e/gui_functional.py` and `ConfigApp/main`; `cli.cmd_gui` invokes `gui.main(['--page', page])`; Existing page identifiers remain valid. `languages`, `more`, and `dataset_prompt` are additional destinations.

## 11. Global invariants

1. No network during typing/learning or startup; the only network operations are explicit user-initiated calls from `linuxboard/update.py` (HTTPS official GitHub + SHA-256 verification; local HTTP only when explicitly enabled for tests).
2. No raw typed text/sentence transcript stored; only model keys/counts.
3. Password/non-prose/excluded/disabled contexts neither assist nor learn. Private mode assists without learning. Debug traces redact text by default and in non-learning contexts; text-bearing diagnostics require explicit `LINUXBOARD_DEBUG_TEXT` in addition to `LINUXBOARD_DEBUG`.
4. Every learned event is reversible and deletion/forget is exact (including deliberate rejection counts).
5. English only default; base model optional; language codes validated generically.
6. Schema and persisted format compatible across changes; migrations preserve user data. Legacy pre-LinuxBoard config/data/autostart and installed files migrate idempotently via `linuxboard/migration.py`; legacy env overrides remain honored as migration identifiers.
7. Tests, golden snapshots and fixtures are not weakened to accommodate regressions.
