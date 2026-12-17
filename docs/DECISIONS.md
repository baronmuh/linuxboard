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
- Evidence: `audit/RESEARCH.md`, `audit/evidence/universal/*`.
- Consequences: probabilistic calibrated scores; language-independent; continuous scripts use grapheme tokens instead of dictionary segmentation.

## ADR-005 — Universal Unicode tokenizer with corpus-profiled mode

- Status: accepted / implemented.
- Decision: NFC; UAX#29-style extended grapheme clusters; word mode groups Unicode letters/marks/connectors; continuous mode emits uncased graphemes while cased-script runs remain words; mode learned from reversible style stats and overridable per language.
- Consequences: RTL/combining/space-free/mixed scripts work generically; no ICU dependency; dictionary word segmentation for space-free scripts remains a documented limitation.

## ADR-006 — Language-adaptive dataset-generation prompt

- Status: accepted / implemented.
- Decision: `dataset_prompt.build_prompt` builds profile-aware interview + writing instructions (script/direction/spacing/casing/dialect), batching with `---`, corpus-quality rules driven by the corpus-quality experiment.
- Evidence: `audit/evidence/universal/corpus_quality_experiment.*`, `tests/test_dataset_prompt.py`.
- Consequences: prompt changes are contract-tested by required behavior phrases; live third-party AI compliance cannot be tested offline.

## ADR-007 — Repository as memory / documentation layout

- Status: accepted; implementation in progress.
- Decision: `AGENTS.md` is the lightweight entry point (pending protected-file approval); `docs/SPEC.md`, `ARCHITECTURE.md`, `CONTRACTS.md`, `PROJECT_MAP.md`, `DECISIONS.md`, `STATUS.md` are the single sources of truth; historical audit reports remain immutable evidence with historical banners; `audit/evidence` is immutable proof, `audit/scripts` are reproducible experiment harnesses.
- Consequences: rationale moves out of code comments; docs are updated only when affected behavior/architecture changes.

## ADR-008 — Contract-first, façade-preserving modularization

- Status: accepted / implemented P2–P5 (GUI, store, prediction package splits behind facades) and P6a (autostart extraction/cycle removal); P6b packaging/CLI/data decisions pending.
- Decision: keep public façades/signatures (`PersonalStore`, `PredictionEngine`, `TypingSession`, `ConfigWindow`, `config`, `cli.main`, `import_text_file`) and compatibility import paths; extract internals incrementally (GUI pages, storage repositories/ledger/languages/datasets, prediction model/spelling/suggestions), one commit per extraction, with baseline golden/characterization tests and full functional/E2E runs after each step.
- Consequences: reduced monolith context cost without breaking callers/tests; no premature layers; any behavior/schema change needs explicit human approval. Page mixins in `ui/gui/`, storage mixins in `storage/`, model mixins in `model/` are implementation details; public module paths `gui`, `store`, `prediction` remain facades with stable APIs.

## ADR-009 — Baseline and non-regression evidence

- Status: accepted / implemented baseline.
- Decision: capture pre-refactor commit, file hashes, AST public API, CLI parser tree, config defaults, SQLite schema, tokenizer/engine golden vectors and error contracts under `audit/evidence/restructure/baseline/`; add contract/characterization tests and a differential comparator before refactoring internals.
- Consequences: every structural change can be compared objectively; existing test assertions must never be weakened; unavailable/untested behavior is listed in `STATUS.md`.
