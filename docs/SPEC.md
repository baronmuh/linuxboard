# Functional specification

This document describes the implemented behavior reconstructed from the runtime code, CLI/GUI tests and E2E harness. Items marked *Ambiguity* need a human decision; unverified host limitations appear in `STATUS.md`.

## 1. Purpose

LinuxBoard: local Linux IBus typing assistant (English only by default) that predicts, completes and autocorrects text, learns from typing and imported `.txt` corpora for any language, keeps statistics privately and reversibly, and offers a GTK4 configuration app plus CLI. No keyboard interception, synthetic keystrokes, clipboard insertion or raw-transcript storage. Normal typing/learning is fully offline; the only network operations are explicit user-initiated update checks/installs from the official GitHub repository.

## 2. Typing and suggestions

- Disabled/excluded/password/non-prose contexts pass input through unchanged and do not learn (level-2 `hint`, purpose `PASSWORD`, `NUMBER`, `DIGITS`, `PHONE`, `URL`, `EMAIL`, excluded apps, terminal purposes). Private mode retains assistance and disables learning. Diagnostic text is redacted by default and always in private or excluded contexts.
- Completion: typing a prefix offers learned-word completions; `Space` accepts a confident inline completion when `accept_completion_on_space` and `inline_completion` are enabled, otherwise commits the typed word with one trailing space.
- Next-word predictions are offered after a space/boundary from interpolated unigram/n-gram statistics and confidence-shrunk skip-gram associations; `Space` never auto-inserts a next-word prediction. `Tab` enters selection mode; arrows cycle; Enter accepts; Escape cancels; click commits without stealing focus.
- Autocorrection on Space applies only above `autocorrect_threshold` and only when `autocorrect`/relevant toggle is enabled; no-change hypothesis protects attested words. `typo_correction` and `accent_correction` select the kind of correction; corrections learn accepted/rejected preference bias. Observed orthographic aliases and an indexed single-edit search cover imported vocabulary, including multiple accents. Context-supported two-edit candidates are selectable suggestions; automatic correction of them requires positive learned feedback.
- Rejected autocorrection: after an automatic correction is committed, if the user removes that corrected word and deliberately retypes the original word, LinuxBoard records an explicit rejection (correction rejected count, deliberate auto-suppression marker, positive vocabulary/context evidence for the typed original, and style counter). The same correction is not applied automatically again (other automatic corrections for that deliberate word are also suppressed); the preference persists across restarts and is reversible by manual deletion, `forget_recent`, dataset/word operations, and respects private mode. Ordinary edits or partial retyping do not count as rejection.
- Native OS interfaces: assistance is disabled by default in launchers/panels/menus/system settings/desktop search/lock-login screens using EWMH window types, compositor process identity, XDG desktop-entry Categories, and logind LockedHint rather than app-name lists. Lock/login always stay off; non-sensitive native interfaces can be overridden per application in settings.
- In-place editing of a committed word before the caret offers panel suggestions only and replaces exactly `edit_word` characters via IBus DeleteSurroundingText + CommitText when accepted.
- Display-only auto-capitalization: learned casing posterior may render a capitalized form/preedit; committed raw text is not rewritten except normal correction rules.
- Dead keys: composed mark handled locally (`NFC`), spacing fallback on Space. Backspace/Escape/focus-out/reset restore or abandon composition according to adapter tests.
- Continuous-script mode (e.g. Han/Kana/Thai): each uncased grapheme cluster commits directly without an added space and triggers next-grapheme prediction; selecting a candidate commits it without a space.
- Mixed-language typing detects language from learned base/personal evidence and context; code-switching uses the same lexicon/model per language.

## 3. Learning and personalization

- Learning sources: accepted commits/words, n-grams (2–4 tokens), skip-gram associations, casing observations (`caps_count`/`corpus_count`), correction accepted/rejected events, style/profile counters, imported datasets, manual words, blocked words.
- Settings gate learning (`learning.enabled`, `learn_words`, `learn_context`, `learn_corrections`, `learn_style`) and `private_mode` disables learning globally; disabled assistant also suppresses assistance/learning.
- Recency weighting uses `advanced.recency_half_life_days` with exponential half-life decay; base/personal/import weights use `advanced.base_weight`, `personal_boost`, `learning.import_weight`. Personal unigram and completion ranking use a sample-size-scaled base prior when personal evidence exists; raw completion acceptance safeguards remain consistent with observed word counts.
- Every learning commit writes materialized counters plus one event-record delta payload (`w/n/a/c/r/s/k`); events are reversible. `r` records deliberate rejected autocorrections in `correction_rejections`; rejected corrections update correction probabilities, context associations and personal vocabulary.
- `forget_recent(seconds|since_ts)` reverses events in a time window; `remove_dataset(id)` reverses that dataset's event contributions without replaying unrelated learning; `reset_learning` clears learned statistics while optionally keeping manual words/blocked entries; `prune_history(days)` trims rollback history while keeping counters.
- `delete_language(lang)` removes all data/registry entries only for that language; disabling a language preserves its statistics. `delete_words/reset_word_statistics/block_word/unblock_word/manual word` are per-word operations.
- Private file permissions (`0700` dirs, `0600` sensitive files); export/import model copies/verifies a consistent SQLite database.

## 4. Languages and imports

- Default settings: `languages=["en"]`, `primary_language="en"`. Only `linuxboard/data/base_en.db` is bundled; missing base models use `EmptyBaseModel`.
- Any BCP-47-like code matching `^[a-z]{2,8}(?:[-_][a-z0-9]{2,8})*$` normalizes to lowercase hyphen form and can be added, configured, enabled, disabled, removed or purged.
- Language profile metadata: display name, script, direction (`auto|ltr|rtl`), tokenization override (`continuous=-1|0|1`), notes; `language_mode()` derives `word` vs `continuous` from imported style profile (`chunks`, `letters`, `cased_chars`, `spaces`, `long_chunks`) unless overridden; small uncased/space-free samples are continuous.
- `.txt` import is incremental UTF-8 with replacement, 64 KiB reads, token-carry across chunks, sentence boundaries across Unicode terminators/newlines, 16k-token batches, bounded n-gram/association per batch, progress callback, cancellation and exact rollback on cancel/error.
- Import auto-registers/auto-enables the language in settings; manual dataset removal reverses its events; pre-existing languages/data remain intact.
- Tokenizer: NFC normalization, apostrophe/hyphen unification, extended grapheme clusters (marks/ZWJ/variation selectors/regional pairs/virama), word mode (Unicode letters+marks+connectors), continuous mode (uncased graphemes + cased word runs), max token length 64, generic sentence/boundary punctuation.

## 5. Dataset-generation assistant

- `build_prompt(lang, target_words, profession, interests, style, include_* , name, script, direction, spaced, cased, dialect, batch_words)` returns a prompt that first asks up to 8 interview questions, waits for answers, confirms language variety/conventions, then requests natural coherent text in the target language with native script/direction/spacing/casing, realistic vocabulary/grammar/morphology/expressions/registers/orthography/associations/professional/everyday scenarios, avoids word lists/repetition/rare-heavy bias, and splits large budgets into coherent batches separated by `---`.
- `size_details(words)` returns `(kilobytes≈words*6/1000, tokens≈words*1.3)`; `SIZE_PRESETS` 5k/15k/40k/80k words; `prompt_summary` gives language/size/tokens summary.
- Training data starts with importing and managing files. Its Create training text subpage has the target language, size, copy button, optional personalization and an expandable live prompt preview.
- *Ambiguity:* prompt labels `LANGUAGE_NAMES` currently contains only en/fr compatibility names; other languages use configured metadata/name or code.

## 6. Configuration and interfaces

- Settings are JSON at `paths.settings_path()` (new `linuxboard` app dir; legacy pre-LinuxBoard settings/data/autostart are migrated automatically and idempotently), atomically written; `config.validate` is total and fills defaults/clamps ranges; unknown top-level keys are preserved. New exclusion settings: `exclusions.native_interfaces` (default true) and `exclusions.native_overrides` (app IDs allowed in non-sensitive native interfaces).
- Default settings and ranges are in `docs/CONTRACTS.md`; `config.load_settings` falls back to defaults on unreadable/invalid JSON.
- CLI (`linuxboard`) provides status/enable/disable/toggle/private/forget/import/datasets/word/search/language/export-model/import-model/reset/autostart/settings/set/gui/tray/doctor/update; exit 0 success, 2 invalid input/usage/not found cases as implemented in `cli.py`. `update check` / `update install` operate only on explicit network access.
- GUI `ConfigWindow` has seven main destinations: Overview, Typing, Languages, Training data, Your words, Privacy and learning, More settings. Secondary pages preserve existing page identifiers and include Appearance, Vocabulary, Applications, Shortcuts, Updates, Advanced and Create training text. Overview identifies the active IBus engine and offers explicit activation. Training removal shows pending progress and refreshes from the committed store; destructive dialogs resolve the async response before applying changes.
- Updates page shows installed version, latest stable release, release notes, progress and errors; **Update LinuxBoard** checks GitHub, downloads HTTPS release archive, verifies SHA-256, validates archive structure/version, backs up, installs atomically, refreshes launcher/IBus component, runs pre/post health checks, reloads IBus and relaunches the settings app on success. Any failure restores the previous working version; interrupted updates are recovered through an atomic journal. Settings, languages, datasets and learned statistics are preserved; database upgrades are backed up/restored on rollback. Confirmation is shown only after successful validation.
- IBus adapter: engine active only when enabled/selected; direct pass-through when gate inactive; panel positioning/size/suffix style from settings; X11 overlay default, native IBus lookup on Wayland/`panel.mode`.
- Hotkeys parsed/normalized/matched by `hotkeys.py`; exclusions evaluated by `apps.app_excluded` (`blacklist`/`whitelist`, optional terminal exclusion, native interface detection/overrides).
- Tray indicator launches config/toggles assistant/private via CLI helpers.

## 7. Acceptance criteria (verified baseline)

- Unit/contract/integration tests, CLI functional, GUI functional, panel, tray, focused-app and real E2E pass at the current LinuxBoard baseline; see `STATUS.md` for verification commands.
- Universal language tests cover import-only operation, predictions, continuous commits and rollback.
- Contract fixtures: `tests/fixtures/contracts/`.
- Non-regression gate and known limitations: `docs/STATUS.md`.
