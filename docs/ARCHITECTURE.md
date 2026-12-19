# Architecture

LinuxBoard architecture with its modular statistical model. Update this file when modules move; keep module boundaries explicit.

## Runtime modules and dependencies

```text
paths.py, migration.py, hotkeys.py, dataset_prompt.py, apps.py, panel.py, tray.py, autostart.py (leaf/platform helpers)
    │
tokenizer.py (pure Unicode text segmentation; imports nothing from project)
    │
    ├── base.py (read-only SQLite base model; imports paths, tokenizer)
    ├── store.py (facade) ──► storage/
    │      ├── common.py    schema v6, SQLite connection, payload codec
    │      ├── queries.py   QueryMixin (read paths)
    │      ├── ledger.py    LedgerMixin (apply/reverse events, forget, prune)
    │      ├── languages.py LanguageMixin (metadata/profile/search/delete)
    │      ├── datasets.py  DatasetMixin (datasets, validated export/import)
    │      ├── lexicon.py   observed-word deletion and orthographic-alias indexes
    │      ├── spelling.py  incrementally updated grapheme language statistics
    │      └── core.py      PersonalStore (lifecycle/transaction and lexical caches)
    ├── prediction.py (facade) ──► model/
    │      ├── common.py     constants + imports
    │      ├── language.py   LanguageMixin (casing/display/language votes)
    │      ├── statistics.py StatisticsMixin (unigram/context LM, PMI)
    │      ├── completion.py CompletionMixin (completions/next words)
    │      ├── correction.py CorrectionMixin (spelling/edits/corrections/suggest)
    │      ├── edit_distance.py bounded grapheme edit-distance verification
    │      └── core.py       PredictionEngine (lifecycle/caches/sync)
    ├── importer.py (streaming .txt import; imports store, tokenizer)
    ├── update.py (stdlib HTTPS GitHub updater, verification, atomic install, rollback, journal)
    │
engine.py (TypingSession state machine; imports prediction, store, tokenizer)
    │
ibus_engine.py (IBus adapter; imports apps, config, engine, hotkeys, panel, paths, prediction, store)
    │
config.py (settings validation/atomic persistence; imports hotkeys, paths)
paths.py imports migration for idempotent legacy layout migration

gui.py (facade) ──► ui/gui/
    common.py (GI imports, shared helpers, CSS), window.py (ConfigWindow core + ConfigApp + main),
    assistant.py, suggestions.py, appearance.py, learning.py, dictionary.py, vocabulary.py,
    training.py, applications.py, shortcuts_advanced.py, update.py (page mixins)
ui/gui/common.py imports autostart.autostart_apply; cli.cmd_gui lazily imports gui.main (one-way cli → gui, no cycle).
cli.py (argparse commands; imports config, paths; lazily imports gui/tray/store/importer)

panel.py (GTK overlay; imports paths/config? uses GTK/X11)
tray.py (GTK/AppIndicator indicator; imports config, store)
```

Monoliths are split behind stable facades; ledger/reversal remains the largest storage module.

## Runtime data flow

1. **Key event:** IBus adapter → `TypingSession.handle_char/space/backspace/tab/escape/enter/arrow` → returns `{consume, commit, ui}`. UI state includes preedit, completion/correction/candidates, selection, buffer, context, sentence_start, editing_word.
2. **Suggestion:** `PredictionEngine.suggest(buffer, context, sentence_start, settings)` queries base + `PersonalStore` unigram/n-gram/association/correction/case statistics, applies smoothing, candidate generation, recursive context scoring and thresholds; caches keyed by settings/cache versions.
3. **Learning commit:** `TypingSession` builds a small delta payload (`w/n/a/c/s/k`) → `PersonalStore.record_event(lang, source, payload, ts, dataset_id, session)` writes materialized tables and event ledger atomically.
4. **Import:** CLI/GUI → `import_text_file(path, lang, store, progress, cancel_event, batch_tokens, dataset_name, timestamp)` → `_ImportBuilder` tokenizes/profiles/splits batches → `record_event(source='import')` → `finish_dataset`; cancel/error → `remove_dataset` reverses only that dataset's observed contributions. Batches are bounded and prioritized by occurrence count and contextual information.
5. **Reversal:** `forget_recent` selects events by timestamp, deletes rows/events, applies exact negative deltas and `_refresh_last_used_locked`; `remove_dataset` reverses selected events through the same ledger machinery, preserving unrelated materialized counts even if their original events were pruned. `prune_history` drops old event rows while retaining materialized counters.
6. **UI/CLI configuration:** atomic `settings.json` via `config.update_settings`; `PersonalStore` separate SQLite `personal.db` under `LINUXBOARD_HOME`/XDG data dir; base DB read-only.

## Storage ownership and invariants

- One personal SQLite database (`store.py`, WAL, busy timeout 8s, synchronous NORMAL, temp_store MEMORY, cache ~8MB) owns all writable data.
- Tables: `meta`, `words`, `ngrams`, `assoc`, `corrections`, `correction_rejections`, `blocked`, `manual_words`, `events`, `datasets`, `style`, `languages`; schema version 6. `correction_rejections` records deliberate rejected autocorrections and reverses through event payload `r`.
- Base SQLite models are read-only and optional; `EmptyBaseModel` supplies zero frequencies/alphabet/prefix. Immutable prefix and context queries are cached. Personal lexical, spelling and unigram-total caches follow committed events and external database revisions; deletion and restoration invalidate the affected caches.
- Personal model imports are copied to an isolated staging database, migrated and validated before replacing the active SQLite database. Exports use a private temporary file and atomic replacement.
- Event payload compact form: `w:{word:delta}`, `n:[[ord,ctx,word,delta]]`, `a:[[a,b,delta]]`, `c:[[wrong,right,delta]]`, `r:[[wrong,right,count]]`, `s:{style_key:delta}`, `k:{word:[caps_delta,corpus_delta]}`; encoded as JSON prefixed by `0x00` or zlib-compressed `0x01`.
- Sensitive files/directories use 0700/0600 modes (`_secure_files`).

## Platform boundaries

- Framework-independent core: `tokenizer`, `base`, `store`, `prediction`, `engine`, `importer`, `config`, `paths`, `hotkeys`, `dataset_prompt`, `apps`.
- GTK/IBus adapters: `ibus_engine`, `gui`, `panel`, `tray`; system packages required at runtime (`gi`, `IBus`, `Gtk 4`, `Gtk 3` (panel and tray), `Adw 1`, `Pango`, `Gdk`). IBus engines release monitors, timers, model caches and the SQLite connection when destroyed. Tests inject fake IBus/panel/session objects (`tests/test_ibus_adapter.py`) and drive real GTK/IBus under Xvfb/openbox (`tests/e2e`).
- Network is isolated to `update.py`, invoked only by explicit user update actions; redirects are validated, updates are serialized by an installation lock, interrupted recovery paths are checked and health probes use isolated data. Clipboard only explicit GUI prompt copy. Native-interface detection is in `apps.py` (EWMH, compositor PID, XDG desktop-entry categories, logind LockedHint). `migration.py` contains legacy identifiers and layout/install migration.

## Target structure

See `DECISIONS.md` ADR-007/008/009. Refactors must preserve public façades (`PersonalStore`, `PredictionEngine`, `TypingSession`, `ConfigWindow`, `config`, `cli.main`, `import_text_file`) and module import paths until explicitly approved.
