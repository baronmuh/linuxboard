# Architectural decisions

## ADR-001 — Python + GTK4/libadwaita + IBus, stdlib core

- Status: accepted / implemented.
- Decision: runtime uses Python stdlib for core model/storage/engine; GTK4/Adw for configuration/overlay, IBus GI for the input method, X11 helpers for focus/panel; no third-party Python packages and no network.
- Consequences: install depends on system GI typelibs; tests inject fakes and run real GTK/IBus under Xvfb/openbox; no `pyproject.toml` currently (install script copies files).

## ADR-002 — Read-only bundled base + optional empty base

- Status: accepted / implemented.
- Decision: bundled SQLite base models are read-only and optional; English is the only default bundled base (`base_en.db`); missing models fall back to `EmptyBaseModel`. Legacy French base is kept only as `tests/fixtures/base_fr.db`.
- Consequences: any language can learn from imports without source changes; existing personal data survives removal of a bundled base; base DBs stay outside user data.

## ADR-003 — Writable personal model as materialized counters + reversible event ledger

- Status: accepted / implemented (schema v5).
- Decision: every learning write stores counters plus a compact delta event (`w/n/a/c/s/k`); rollback replays exact negative deltas or replays remaining events for dataset removal; no raw text stored.
- Consequences: exact `forget_recent`, dataset removal, export/import; payload merge/finalize contract must stay stable; event pruning preserves counters.

## ADR-004 — Pooled smoothed statistical model, no language rules

- Status: accepted / implemented.
- Decision: pooled Witten-Bell interpolated n-grams (word or grapheme tokens), skip-gram associations, learned character n-gram spelling model, learned casing posterior, correction-preference bias, grapheme edits and OOV floors; no per-language vocabulary/rule tables. Smoothing comparison showed absolute discounting not better on held-out data.
- Evidence: `tests/test_next_prediction.py`, `tests/test_engine.py`.
- Consequences: probabilistic calibrated scores; language-independent; continuous scripts use grapheme tokens instead of dictionary segmentation.

## ADR-005 — Universal Unicode tokenizer with corpus-profiled mode

- Status: accepted / implemented.
- Decision: NFC; UAX#29-style extended grapheme clusters; word mode groups Unicode letters/marks/connectors; continuous mode emits uncased graphemes while cased-script runs remain words; mode learned from reversible style stats and overridable per language.
- Consequences: RTL/combining/space-free/mixed scripts work generically; no ICU dependency; dictionary word segmentation for space-free scripts remains a documented limitation.

## ADR-006 — Language-adaptive dataset-generation prompt

- Status: accepted / implemented.
- Decision: `dataset_prompt.build_prompt` builds profile-aware interview + writing instructions (script/direction/spacing/casing/dialect), batching with `---`, corpus-quality rules driven by the corpus-quality experiment.
- Evidence: `tests/test_dataset_prompt.py`.
- Consequences: prompt changes are contract-tested by required behavior phrases; live third-party AI compliance cannot be tested offline.

## ADR-007 — Repository as memory / documentation layout

- Status: accepted; implemented (`AGENTS.md` + `docs/` living sources).
- Decision: `AGENTS.md` is the lightweight entry point; `docs/SPEC.md`, `ARCHITECTURE.md`, `CONTRACTS.md`, `PROJECT_MAP.md`, `DECISIONS.md`, `STATUS.md` are the single sources of truth; test fixtures and functional tests live under `tests/`.
- Consequences: rationale moves out of code comments; docs are updated only when affected behavior/architecture changes.

## ADR-008 — Contract-first, façade-preserving modularization

- Status: accepted / implemented P2–P5 (GUI, store, prediction package splits behind facades) and P6a (autostart extraction/cycle removal); P6b packaging/CLI/data decisions pending.
- Decision: keep public façades/signatures (`PersonalStore`, `PredictionEngine`, `TypingSession`, `ConfigWindow`, `config`, `cli.main`, `import_text_file`) and compatibility import paths; extract internals incrementally (GUI pages, storage repositories/ledger/languages/datasets, prediction model/spelling/suggestions), one commit per extraction, with baseline golden/characterization tests and full functional/E2E runs after each step.
- Consequences: reduced monolith context cost without breaking callers/tests; no premature layers; any behavior/schema change needs explicit human approval. Page mixins in `ui/gui/`, storage mixins in `storage/`, model mixins in `model/` are implementation details; public module paths `gui`, `store`, `prediction` remain facades with stable APIs.

## ADR-009 — Baseline and non-regression evidence

- Status: accepted / implemented baseline.
- Decision: preserve public API, CLI parser tree, config defaults, SQLite schema, tokenizer/engine golden vectors and error contracts through the fixtures under `tests/fixtures/contracts/`.
- Consequences: every structural change can be compared objectively; existing test assertions must never be weakened; unavailable/untested behavior is listed in `STATUS.md`.

## ADR-010 — Deliberate rejected autocorrections are explicit statistical feedback

- Status: accepted / implemented.
- Decision: an automatic correction arms a session-level tracker using the committed correcting word; surrounding-text sync and a backspace fallback detect when the user deletes the corrected token, and a deliberate retyping of the original word records negative correction feedback (`c` rejection + `r` deliberate rejection), positive personal vocabulary/context evidence for the original word and a style counter. Deliberate rejections suppress automatic correction for that word (including other correction targets); manual selection remains possible. Ordinary editing does not trigger feedback. Tracker state is session-local, preferences persist in SQLite, and all feedback flows through the event ledger so `forget_recent`, dataset removal, word deletion, reset and private mode behave consistently.
- Evidence: `tests/test_engine.py::RejectedCorrectionTests`, schema v6 contract snapshots.

## ADR-011 — Native OS interfaces are excluded by default using desktop-aware signals

- Status: accepted / implemented.
- Decision: `apps.py` classifies focused interfaces using X11 EWMH window types (`DOCK/DESKTOP/MENU/POPUP_MENU/DROPDOWN_MENU/TOOLBAR/NOTIFICATION/COMBO/DND`), compositor/desktop-shell process identity (`_NET_SUPPORTING_WM_CHECK` PID vs active PID), XDG desktop-entry `Categories` (`Settings`, `DesktopSettings`, `System`, `Screensaver`, `LockScreen`) indexed from installed `.desktop` files, and logind `LockedHint` for lock/login screens. No hardcoded application-name list is used for this classification. `exclusions.native_interfaces` enables it by default; `exclusions.native_overrides` allows non-sensitive native interfaces per application via the Applications page; lock/login and password fields are never overridable. IBus purpose hints remain the primary gate for terminals/passwords/non-prose fields.
- Consequences: generic and desktop-entry-driven across GNOME/KDE/XFCE-style desktops on X11; Wayland compositors do not expose focused native window identity to IBus, so automatic native-window classification is X11-only while lock detection works via logind and manual exclusions still apply.

## ADR-012 — Project renamed to LinuxBoard with idempotent migration

- Status: accepted / implemented.
- Decision: official name/package/command/IBus engine is LinuxBoard/`linuxboard`; new identifiers are `org.linuxboard.Assistant`/`Config`, `org.freedesktop.IBus.LinuxBoard`, `linuxboard.xml`, `linuxboard` app dirs, `LINUXBOARD_*` env vars, config/data paths under XDG `linuxboard`, GitHub `baronmuh/linuxboard`. `linuxboard/migration.py` holds the strictly necessary legacy identifiers and idempotently moves/copies legacy user settings, personal database, imported data and autostart entries, upgrades v5→v6 schema additively, and cleans legacy installed entrypoints during install/uninstall. Git history is not rewritten.
- Evidence: `tests/test_migration.py`, refreshed contract snapshots `tests/fixtures/contracts/`, exhaustive repository search.

## ADR-013 — Built-in GitHub updater with verification, health checks and automatic rollback

- Status: accepted / implemented.
- Decision: `linuxboard/update.py` (stdlib only, lazy user-initiated network) queries the official repository's latest non-draft/non-prerelease release, requires `linuxboard-<version>.tar.gz` + `SHA256SUMS`, enforces HTTPS GitHub hosts (local HTTP only under explicit test override), rejects unsafe/oversized archive members and version mismatches, validates a staged package with an isolated health probe, journals and backs up the current program + runtime data, swaps program entries atomically while preserving user data, refreshes launcher/IBus component, runs pre/post health checks (isolated config/store + prediction smoke + GUI/IBus import), restarts IBus, and restores the previous program on failure. New update journals preserve concurrent runtime changes because health probes operate exclusively on isolated data; legacy journals retain their runtime-backup recovery behavior. Interrupted updates are recovered from the journal on next run. GUI Updates page runs the workflow in a background thread with progress/errors/success confirmation and relaunches itself after validation; CLI exposes `update check|install`.
- Evidence: `tests/test_update.py` (local HTTP feed: success, checksum failure, unsafe archive, post-health rollback, interrupted journal recovery), `tests/e2e/gui_functional.py`, published GitHub release verification.

## ADR-014 — Current contract baseline refresh

- Status: accepted / implemented.
- Decision: active contract tests compare against the LinuxBoard fixtures under `tests/fixtures/contracts/` using `tests/contract_snapshot_helpers.py` (schema v6, new config keys, CLI update commands, renamed runtime API).


## ADR-015 — Data-driven candidate indexing and contextual calibration

- Decision: index deletion signatures of observed personal vocabulary over Unicode graphemes, verify exact single-edit candidates and update indexes and character probabilities from the committed event stream. Search normalized accent and connector aliases from the actual lexicon. Use banded two-edit verification only for context-supported fallback candidates, with learned acceptance required for automatic application. No word-specific exceptions or new runtime dependencies.
- Ranking: retrieve context-supported prefix words before ranking, interpolate skip-gram associations according to contextual backoff mass and association reliability, and adapt the base unigram prior to the effective personal sample size. Development experiments selected the association weight, personal spelling coefficient and no-change prior. Completion acceptance preserves raw word-count safeguards.
- Evidence: `tests/test_lexicon.py`, `tests/test_contextual_completion.py`, `tests/test_contextual_edit_distance.py`, `tests/test_next_prediction.py`.

## ADR-016 — Bounded informative training and data integrity

- Decision: expand batch context budgets by the experimentally selected factor of 16, prioritize count and relative contextual information, and repair UTF-8/grapheme/token boundaries across streaming chunks. Keep the schema and ledger encoding unchanged.
- Decision: share exact event reversal between dataset deletion and history forgetting. Do not rebuild unrelated learning from a pruned ledger. Validate and migrate a staged copy before importing a personal database; export through a private atomic temporary file.
- Decision: validate every update redirect and recovery path; serialize updates, preserve failed-recovery material and isolate health probes. Release IBus lifecycle resources and redact diagnostic text by default and in private/non-learning contexts.

## ADR-017 — Personalized corpus prompt and empirical evaluation

- Decision: separate the interview from generation explicitly and require clean native-language prose, naturally repeated contextual sequences, representative vocabulary and morphology, correct casing, real sentence/message boundaries, category preferences and output-only text. Honor exact final-batch size and remove contradictory or redundant instructions.
- Evidence: `tests/test_dataset_prompt.py`. The quality of generated output depends on model instruction-following and the user profile.

## ADR-018 — Task-oriented settings and confirmed data operations

- Decision: provide a compact overview, distinct language and training workflows, and secondary pages for specialized settings. Keep existing page identifiers and all preferences accessible. Optional prompt personalization and preview are expandable.
- Decision: finish asynchronous confirmation results before executing callbacks; show pending dataset removal and update the list after the store transaction. Refresh visible data when another connection changes it. Preserve active language selections while rebuilding models.
- Evidence: `tests/e2e/gui_functional.py` exercises actual confirmation buttons, cancellation, external dataset changes, navigation, keyboard activation and settings reset.
