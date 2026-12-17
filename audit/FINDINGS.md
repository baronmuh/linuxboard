# Findings

> **Historical phase report.** This file is kept as immutable evidence for an earlier phase; current behavior, contracts and architecture are defined in [`docs/SPEC.md`](../docs/SPEC.md), [`docs/CONTRACTS.md`](../docs/CONTRACTS.md), [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) and [`docs/STATUS.md`](../docs/STATUS.md). Counts/behavior below may be superseded.


Baseline: commit `6d6dfd0` ("baseline: initial Gboard for Linux implementation").
Every finding below lists the baseline evidence, the fix commit, and the
regression test/evidence used to re-verify it. Severity: C critical, H high,
M medium, L low. The complete commit sequence is in `git log --oneline`.

| ID | Sev | Status | Summary | Baseline evidence | Fix / regression test |
|---|---|---|---|---|---|
| F-01 | C | fixed | Malformed settings JSON types crashed `config.validate()` / engine / GUI | `evidence/baseline/probe_config_fuzz.log` | `87cfdd9`; `test_support.ConfigTests.test_malformed_settings_never_crash_and_are_coerced`, `test_validation_clamps_and_repairs` |
| F-02 | C | fixed | Nested strings/bools not coerced (`'false'` truthy), invalid colours accepted | same | `87cfdd9`; same config tests plus final `unittest.log` |
| F-03 | H | fixed | `forget_recent(lang=…)` ignored `lang` with imports; `seconds=None` TypeError; no restored-stat counts; CLI printed 0 | `evidence/baseline/probe_feature_toggles.log` | `2936de2`, `5c33d87`; `test_forget_recent_language_filter_applies_to_imports`, `test_forget_recent_missing_window_raises_value_error`, `test_forget_reports_restored_counts_and_rejects_bad_duration` |
| F-04 | H | fixed | `show_predictions_after_space` and `advanced.max_candidates` had no effect | `probe_feature_toggles.log` | `5488787`, `3ab3edf`; `test_show_predictions_after_space_setting_is_honoured`, `test_max_candidates_setting_changes_search_depth` |
| F-05 | H | fixed | `forget_recent` used per-delta OR queries; large recent imports slow/blocking | benchmark added | `626bfd3`; `evidence/baseline/probe_import_scaling.log` vs `evidence/final/import_scaling_2mb.log` and `_6mb.log` |
| F-06 | M | fixed | Dataset rows displayed "imported never" (`created_at` instead of `imported_at`) | code + GUI functional | `22389f4`; `gui_functional.log` check "imported dataset shows a real import time" |
| F-07 | M | fixed | Typo/accent corrections were coupled to the autocorrect master switch | `probe_feature_toggles.log` | `5488787`; `test_correction_kind_toggles_are_independent` |
| F-08 | M | fixed | Word operations were case-sensitive while add lowercased | `probe_feature_toggles.log` | `2936de2`; `test_word_management_api_is_case_insensitive`, `test_word_management_and_forget` |
| F-09 | M | fixed | IBus consumed releases of keys whose press was passed through whenever suggestions were visible | `probe_key_release.log` | `b337d81`; `test_ibus_adapter.KeyReleaseTrackingTests` (6 tests) |
| F-10 | M | fixed | Panel size not applied live; GTK CSS provider leaked on panel recreation | code | `d4c3854`, `e48a090`; `panel_functional.log` (10/10), E2E "panel.size hot-reloads while composing" |
| F-11 | M | fixed | GUI cancel button re-enabled immediately; external settings didn't refresh app list; dead `_file_dialog` | code | `22389f4`; `gui_functional.log` cancel/external-refresh checks |
| F-12 | M | fixed | Generic import failure left partial statistics materialised | test added | `fb64ed0`; `test_failed_import_rolls_back_partial_statistics`, `test_cancel_rolls_back_partial_import` |
| F-13 | M | fixed | X11 ctypes signatures incomplete; frame-walk dead; unused attributes query | `probe_x11_no_wm.log` | `5c4c329`; `apps_functional.log` (9/9, including WM reparenting frame) |
| F-14 | L | fixed | Next-word denominator ignored `import_weight` asymmetry | code | `5488787`; `test_personal_next_word_denominator_respects_import_weight` |
| F-15 | L | fixed | `sync_surrounding` wrote non-existent `_sentence_len` attribute | code | `3ab3edf`; `test_surrounding_context_updates_sentence_length` |
| F-16 | L | fixed | CLI invalid duration traceback; tray polled/parsed JSON every 600 ms without a cache | code | `5c33d87`, `ffbf48a`; `test_forget_reports_restored_counts_and_rejects_bad_duration`, `tray_functional.log` |
| F-17 | L | fixed | Dead code: `looks_sensitive`, unused prediction/base/store helpers and attributes, CLI dead helper, unused imports | grep/AST scan | `b740877`, `2f4936f`; AST unused-import scan clean, `unittest.log` |
| F-18 | L | fixed | Tray re-parsed unchanged settings JSON every 600 ms | code | `ffbf48a`; `tray_functional.log` check "unchanged settings polling does not re-parse JSON" |
| F-19 | L | fixed | `import_from` allowed importing the personal DB into itself; search limits/offset unclamped | code | `2936de2`; `test_import_model_into_itself_is_rejected_and_search_limits_clamped` |
| F-20 | L | fixed | GUI retention combo hid validated custom values; dataset error status | code | `1c1a452`, `22389f4`; `gui_functional.log` "custom retention value is shown accurately" |
| F-21 | C | fixed | Focus-out / sensitive-field transition committed the in-progress preedit into the **password field** (IBus routed the commit to the newly focused widget). Observed `password="lang"` in a real GTK4 client. | found by new E2E step 8b | `7192041`; `test_entering_password_discards_in_progress_composition`, `test_focus_out_discards_uncommitted_composition`; E2E "moving from active composition into password discards the preedit and never leaks it" and "direct click into password discards composition" (`final/e2e.log` lines 31–32) |
| F-22 | H | fixed | High-diversity import exploded n-grams/associations (2.1 MB random text → 880k n-grams, 86 MB DB, import 8.5 s) and `forget_recent` exceeded 45 s; 6.3 MB case timed out >77 s. | `evidence/baseline/probe_import_scaling.log` | `c4a63d7` (per-batch top-N pruning), `626bfd3` (temp-table joins); after: 2.1 MB → 1.7 MB DB, 1.86 s import, 0.13 s forget; 6.3 MB → 3.6 MB, 5.89 s, 0.30 s (`final/import_scaling_*.log`); `test_import_bounds_rare_ngram_explosion` |
| F-23 | H | fixed | GUI language controls reset the primary language and re-enabled the just-disabled language when switching away from English primary (stale `_primary_values` during `set_model` signal) | found by expanded GUI functional test | `6fc2e26`; `gui_functional.log` "primary language writes and reorders languages", "disabling English leaves French primary", "back to English-only setup" |
| F-24 | M | fixed | `search_vocabulary`/CLI `search` hid blocked-only words, so blocked words could not be reviewed/unblocked from CLI search | expanded CLI suite | `5120325`; `test_blocked_word_listed_by_search_and_count`; CLI functional search block check |
| F-25 | M | fixed | Personal database, WAL, config/data directories and exported `.gboard` models were created world-readable under a normal umask | code review | `c616746`; `test_personal_data_files_are_owner_only`; `security_scan.log` |
| F-26 | M | fixed | Switching panel mode custom→native/Wayland returned before releasing the old overlay window and CSS provider | unit test found while reviewing | `e48a090`; `test_wayland_selects_native_lookup_table`; E2E "switching panel mode to native closes the overlay…" |
| F-27 | L | fixed | CLI could print a traceback on unexpected runtime errors; invalid shortcut specs were accepted unnormalised | CLI suite | `5120325` (CLI clean errors), `d13e5e0` (config shortcut validation); `cli_functional.log`, config validation tests |
| F-28 | L | fixed | Missing E2E coverage for active-composition → password transitions, direct click into password, live panel size/mode hot-reload, mid-composition disable | audit gap | `46a476b`, tests in `final/e2e.log`; `gtk_client` now reports focus widget and clears stale preedit |
| F-29 | L | fixed | Documentation lacked the new safety semantics, pruning bounds, permission guarantees and current test counts | README diff | `1c1a452` |
| F-31 | M | fixed | `scripts/uninstall.sh` ignored `--prefix`/unknown options and always removed `$HOME/.local` paths; automated install check exposed it | install/uninstall run | script parses `--prefix`/`--help`, rejects unknown options; `evidence/final/install.log` verifies install → doctor → uninstall in `/tmp` with user home untouched |
| F-30 | L | mitigated (platform limit) | Wayland focused-application detection returns `None`; application lists cannot be evaluated there and whitelist mode fails closed. No Wayland compositor exists in this container, so real Wayland E2E is untested. | code + unit | documented in README; `test_wayland_selects_native_lookup_table`, native lookup render tests (`test_ibus_adapter.py`); limitation in final report |
| F-32 | M | fixed | Space could auto-accept a completion that was not displayed inline when `inline_completion` was off; cache ignored visibility/acceptance toggles | UX audit | `fd752a4`; `test_inline_completion_off_requires_explicit_selection`, `test_inline_completion_toggle_invalidates_prediction_cache` |
| F-33 | M | fixed | Numeric, phone, URL and email fields received preedit/panel while typing (spaces/decimals at risk) | UX audit + E2E | `8f5bba2`; E2E F11 `number='42.5' preedit=''`, `'42.5 '`; unit purpose tests |
| F-34 | H | fixed | Editing a committed word (`maman` → Backspace twice → `mam`) treated the caret as a new boundary: no suggestions for `mam`, no way to replace the already-typed word | UX audit | `096cc5d`; `InPlaceEditingTests`; E2E `backspacing into a committed word…`, `Space replaces… once` |
| F-35 | M | fixed | Mid-word typing, resting at an existing word end, cleared fields and blank sentence starts showed insertable/noisy predictions; context bled across sentence boundaries | UX audit | `096cc5d`, `8f410f0`; `test_mid_word_typing_is_literal…`, `test_cursor_inside_existing_word…`, `test_clearing_field_hides_predictions`, `test_context_resets_at_sentence_boundary…` |
| F-36 | M | fixed | French elisions (`l'ecole`, `j'espere`, `l'hopital`, `jusqu'a`) never received accent correction | UX audit | `c17d110`; `test_french_elision_accent_autocorrection`; E2E `l'école ` |
| F-37 | M | fixed | `auto_capitalize` rewrote raw typed lowercase characters instead of only suggestions | UX audit | `c17d110`; extended `test_auto_capitalize_only_at_sentence_start` |
| F-38 | H | fixed | Correctly spelled valid French words (`mange`, `regarde`, `sais`, `la`, `ou`, `a`) were silently autocorrected to accented homographs (`mangé`, `là`, `où`…) | UX audit probe | `f4adf0e`; `test_valid_french_words_are_not_silently_accented`; E2E `je mange ` unchanged |
| F-39 | L | fixed | English pronoun `i` was not capitalized to `I` | UX audit | `f4adf0e`; `test_english_pronoun_i_is_capitalized`; E2E `I ` |
| F-40 | L | fixed | Sentence-start capitalization missed after opening/closing quotes and brackets (`"`, `(Hello.) `) | UX audit | `2cc9942`, `ea6d100`; `test_sentence_start_ignores_opening_quotes_and_brackets` |
| F-41 | L | fixed | GUI duplicated `auto_capitalize` and `start_at_login`, had a misleading completion subtitle, and kept the suffix colour picker enabled for non-colour styles | UX audit | `1feeabd`, `2cc9942`; GUI functional 119/119 (duplicate-key skips removed by deletion; colour sensitivity checks) |
| F-42 | L | fixed | Deleting a trailing space into edit mode and pressing Space again re-learned the word, inflating frequencies | UX audit | `3eecd5a`; `test_restoring_trailing_space_in_place_does_not_relearn_word` |
| F-43 | L | fixed | Quoted words (`'hello'`) were learned/contextualised with outer apostrophes | UX audit | `19e8628`; `test_quoted_word_is_learned_without_surrounding_quotes` |
| F-44 | L | fixed | Unhandled keys left in-place edit state active | UX audit | `0cc3beb`; `test_unhandled_key_exits_inplace_edit_cleanly` |
| F-45 | L | fixed (harness) | Rapid typing E2E failed at 1 ms xdotool delay; diagnosed as test predicate returning before preedit signal cleared, not dropped characters | UX audit rerun | `52a3b11`; strengthened wait predicate; `evidence/final/e2e_delay1.log` 40/40 passes |
| F-46 | H | fixed | Linguistic intelligence depended on hardcoded alphabets, QWERTY/AZERTY adjacency tables, language-conditional edit costs and per-language accent/apostrophe lookup builders | `git show 65e6e21:gboard_linux/prediction.py` (`ALPHABET`, `FR_EXTRA`, `ADJ_EN`, `ADJ_FR`, `ACCENTED_CHARS`); `base.py` `_build_apostrophe`/`_build_deaccent` | `0116cbb`, `b03e77b`, `c0dd68e`; learned `alphabet()`/`spelling_logprob()`/`alias_variants()`; `StatisticalBaseModelTests`; `evidence/architecture/evaluate_intelligence_after.*` |
| F-47 | H | fixed | English-only `i` capitalization rule and single-letter literal exception; casing had no learned model | `git show 65e6e21:gboard_linux/prediction.py` capitalization branch; `corrections()` `typed != "i"` | `65e6e21`, `0116cbb`, `d37b181`; `word_case_stats` + case posterior; `test_generalizes_accent_and_capitalization_to_unseen_imported_words`, `test_case_statistics_are_learned_and_rolled_back`, `test_english_pronoun_i_is_capitalized` |
| F-48 | H | fixed | Next-word scoring was unsmoothed additive counts with fixed order priors and no backoff; no learned spelling/context evidence ranked corrections | `git show 65e6e21:gboard_linux/prediction.py` `next_words`/`_ctx_distribution` | `0116cbb`; pooled count mixture + recursive Witten-Bell interpolation + skip-gram association + character-model correction scoring; before/after tables in `audit/ARCHITECTURE_REPORT.md` |
| F-49 | M | fixed | Base frequency prior truncated at 40k entries, leaving real words unattested and causing false corrections (`distinguishes`→`distinguished`, `inflection`→`infection`) | `evidence/architecture/evaluate_intelligence_after.*` (baseline false examples) | `0116cbb`, `c0dd68e`; full 50k lists + rebuilt `base_en.db`/`base_fr.db`; false-correction rate EN .013 → .008, FR 0 |
| F-50 | M | fixed | Initial statistical rewrite increased per-key latency/RSS and peak memory through per-candidate SQL and uncached context evaluation | benchmark runs during implementation | `0116cbb` caching/batch-query/context-model optimizations; typing p99 1.98 ms, 133 unit tests, benchmark logs in `evidence/architecture/bench_prediction.txt`; residual latency/RSS trade-off disclosed in `ARCHITECTURE_REPORT.md` §5–6 |
| F-51 | — | implemented | No guided way for users to create high-quality personalized `.txt` datasets for the actual n-gram/character/casing learner | requirements review | `a3c5512`; `gboard_linux/dataset_prompt.py` + **Personalized dataset assistant** section in Training data; `tests/test_dataset_prompt.py` (4), GUI functional 127/127, `evidence/architecture/dataset_prompt_sample.txt` |
| F-52 | H | fixed | Engine/import/config/GUI hardcoded English+French only (`"unsupported language"`, checkbox pairs, fixed combos) and required a bundled base dictionary for every language | requirements review 2026 universal phase | English-only default; optional/missing base models (`EmptyBaseModel`); import accepts any BCP-47-like code and auto-registers; GUI/CLI language manager adds/configures/switches/removes/deletes; legacy French base only in `tests/fixtures/base_fr.db`, existing personal data preserved; `test_default_install_ships_english_only`, `test_import_only_arbitrary_language_corrects_and_predicts`, GUI functional 133/133 |
| F-53 | H | fixed | Tokenizer regex excluded combining marks and could not segment space-free scripts (Chinese/Japanese/Thai) or mixed scripts; engine rejected marks; completions rejected marks | universal phase | `tokenizer.py` NFC + UAX#29-style grapheme clusters + word/continuous mode learned from corpus profile; engine commits continuous graphemes directly and predicts next grapheme without spaces; `test_unicode_grapheme_and_token_segmentation`, `test_continuous_script_direct_commit_and_next_grapheme_prediction`, universal evaluation zh/ja/th |
| F-54 | H | fixed | Dataset prompt was an English-oriented template that did not adapt to script/direction/spacing/casing/dialects or multi-batch generation, and did not encode empirically validated corpus guidance | universal phase | `dataset_prompt.py` redesigned: interview about dialect/region/script/conventions; conditional RTL/no-space/no-case/script brief; coherent batches with `---`; empirically validated corpus-quality instructions (45/20/15/10/10 registers, morphology, idioms, collocations); 8 prompt tests + GUI 133/133; corpus-quality experiment evidence |
| F-55 | M | fixed | Language detection ignored single personal/import-only word evidence (weight capped at .3 < .5 threshold), so mixed-language typing fell back to primary language | universal phase | `guess_lang` personal evidence weighted 0.55–1.0, threshold .25; context votes updated; `qaa`/ar+en code-switch completion verified |
| F-56 | M | fixed | Small single-script imports (e.g. one Chinese sentence) were misclassified as word mode and discarded long tokens; no corpus profile persisted/overridable | universal phase | Profile stats store `cased_chars`/spaces/chunks; small-corpus heuristic; user override in language profile; `test_continuous_script...`, small Chinese import verified |
| F-57 | M | fixed | Import-only corrections over-corrected unseen clean words (Arabic 5.7%, Korean 4.4%) and already-attested single-occurrence words were treated OOV | universal phase | Attestation threshold conditioned on presence of a base lexicon; separate OOV floor `OOV_KEEP_SCORE_NO_BASE=.55`; Korean false 4.4%→1.4%, German 0%, Arabic ~1.3–2.9%; typo recall trade-off disclosed |

## Verified strengths (baseline and final)

* Real GTK4 IBus E2E flow (Xvfb + openbox + D-Bus + real IBus daemon/panel):
  completion, Space acceptance, next word, selection mode, autocorrection,
  French elision/valid-word safety, English pronoun capitalisation, in-place
  edit replacement, numeric-field passthrough, mouse click on suggestion,
  password/terminal fields, global shortcuts, app exclusion, live hot-reload,
  mid-composition transitions — **40 checks pass**, including **40/40 at 1 ms
  key delay**.
* Unit suite: **143 tests pass** after the universal language phase (133 after the
  data-driven EN/FR phase; 125 before); adapter tests cover key release bookkeeping,
  panel lifecycle, native lookup push, Wayland mode selection and
  DeleteSurroundingText ordering.
* Functional suites: GUI **133**, CLI 30, X11 panel 10, tray 11,
  focused-app 9; real E2E passes at 2 ms and 1 ms key delay.
* Universal held-out evaluation: 14 languages imported **with no bundled base
  dictionary** (English, French, Arabic, Chinese, Japanese, Korean, Hindi, Thai,
  Swahili, Turkish, German, Spanish, Russian, Vietnamese); next-token top-5
  .057–.682, latency median .077–.110 ms, import 45k–152k tok/s, DB 0.48–1.22 MB;
  Chinese/Japanese/Thai continuous grapheme direct-commit verified; learning
  curves and large-corpus scaling show additional data improves top-1/top-5;
  see `audit/UNIVERSAL_REPORT.md` and `evidence/universal/`.
* Data-driven intelligence (held-out evaluation, `evidence/architecture/`):
  EN completion/keystroke savings +7–34% relative, EN imported next-word top-5
  .233 → .257, FR base next-word top-5 .253 → .262, false corrections EN
  .013 → .008 and FR 0; 20 MB import ~369k tok/s and live-engine probes median
  0.02 ms; `forget_recent` 0.06 s with exact rollback. Full before/after table,
  trade-offs and commands: `audit/ARCHITECTURE_REPORT.md`.
* 20 MB import: 2,580,938 tokens in 6.82 s (378,429 tokens/s), importer RSS 21 MB,
  DB 0.6 MB, live engine probes median 0.02 ms / max 0.86 ms.
* Typing latency (158-char passage): median 0.139 ms, p95 0.541 ms, p99 0.702 ms,
  max 0.767 ms; warmed repeated typing max 1.08 ms (baseline 36.8 ms).
* High-diversity rollback after fixes: 2.1 MB → 0.12 s; 6.3 MB → 0.29 s.
