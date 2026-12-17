# Requirements checklist

> **Historical phase report.** This file is kept as immutable evidence for an earlier phase; current behavior, contracts and architecture are defined in [`docs/SPEC.md`](../docs/SPEC.md), [`docs/CONTRACTS.md`](../docs/CONTRACTS.md), [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) and [`docs/STATUS.md`](../docs/STATUS.md). Counts/behavior below may be superseded.


Status legend: **V** verified by executed evidence · **P** partially verified
(platform-dependent part untested in this sandbox) · **F→V** failed at baseline,
fixed and re-verified · **U** untested.

Evidence root: `audit/evidence/baseline/` (before fixes) and
`audit/evidence/final/` (after fixes). Requirement IDs also appear in
`FINDINGS.md` and `FINAL_REPORT.md`.

| ID | Requirement | Baseline | Final | Evidence / notes |
|---|---|---|---|---|
| 1.1 | Native IME using standard framework (IBus/Fcitx5) | V | V | Real IBus daemon + engine + component XML in `final/e2e.log` |
| 1.2 | Support both Wayland and X11 | P | P | X11 verified end-to-end. Wayland selection of native IBus lookup and hiding the X11 overlay are unit-tested (`test_ibus_adapter.py`), but no Wayland compositor exists in this container → real Wayland E2E untested |
| 1.3 | Integrate with GTK, Qt, Electron, browsers, editors | P | P | Real GTK4 IBus client verified (`final/e2e.log`). Qt/Electron/browsers/editors are not installed; they use the same standard IBus protocol but were not executed |
| 1.4 | Preserve user's existing keyboard layout | V | V | Engine uses keyval unicode, never changes XKB; FR accents/dead keys unit tests (`final/unittest.log`) |
| 1.5 | Native composition, cursor, surrounding text, insertion | V | V | Preedit/commit/lookup calls, surrounding pull/push, SetCursorLocation; E2E above-caret geometry + hot-reload (`final/e2e.log`) |
| 1.6 | No global interception, keylogging, synthetic keys or clipboard | V | V | `security_scan.log`: no socket/network imports, no xdotool/XTest/uinput/clipboard APIs in runtime; only IBus ProcessKeyEvent/CommitText |
| 1.7 | Never interfere with mouse, scrolling, shortcuts, window manager | V | V | Override-redirect non-focusable overlay; E2E click suggestion then typing continues; non-chord keys pass through; pointer/scroll not captured (code) |
| 1.8 | Normal typing when unavailable/disabled | V | V | E2E disabled pass-through `hi`, mid-composition disable preserves raw text; unit disabled/password/terminal tests |
| 1.9 | Auto-disable assistance/learning in password & sensitive fields | F→V | V | Baseline leaked active preedit into password (F-21). Fixed: focus-out/sensitive content-type discards preedit; E2E covers F6 transition and direct mouse click, plus masked typing/no learning; unit PASSWORD/PIN/private-hint tests |
| 2.1 | Context-aware predictive text | V | V | Next-word context queries; E2E `I would like to` predictions; unit context tests |
| 2.2 | Word autocompletion | V | V | `dev`→`development` E2E; unit tests |
| 2.3 | Next-word prediction | V | V | E2E; unit tests; explicit-selection rule |
| 2.4 | Intelligent autocorrection | V | V | `recieve`→`receive` E2E; threshold/bias tests |
| 2.5 | Typographical error detection | F→V | V | `adn`→`and`; independent toggle fixed (F-07) and tested (`test_correction_kind_toggles_are_independent`) |
| 2.6 | Context-aware spelling & accent correction (EN/FR) | V | V | `etre`/`recu`→`être`/`reçu`; `l'ecole`→`l'école`; `resume` context; valid words (`mange`, `la`, `ou`, `a`) never silently accented (F-38); unit/E2E |
| 2.7 | Personalized vocabulary | V | V | Store + dictionary + import tests; GUI/CLI functional |
| 2.8 | Continuous learning from writing habits | V | V | Typing ledger unit tests; E2E normal vs private mode |
| 2.9 | Learn frequencies, word combinations, sentence patterns, style | V | V | words/ngrams/assoc/corrections/style tables; importer + engine tests; rare contexts pruned per batch (documented) |
| 2.10 | Consider current word + surrounding sentence context | V | V | `sync_surrounding`, context words, sentence length tests; E2E Backspace/context |
| 3.1 | Lightweight non-intrusive floating panel, up to 5 ranked suggestions, above cursor | V | V | X11 overlay geometry verified in E2E (`bar y`, `entry y`, mapped); screenshots in `final/screenshots/` |
| 3.2 | Follow cursor without stealing focus / interfering mouse/scroll | V | V | E2E click candidate then typing continues; cursor-location reposition; panel tests |
| 3.3 | Tab enters suggestion-selection mode | V | V | E2E selection screenshot + state; unit tests |
| 3.4 | Arrow keys navigate suggestions | V | V | E2E Down Down → `understand`; unit tests |
| 3.5 | Enter accepts highlighted suggestion | V | V | E2E commit `understand` |
| 3.6 | Escape exits suggestion-selection mode | V | V | Unit selection escape; E2E Escape outside selection passthrough |
| 3.7 | Space accepts active automatic completion then inserts space | V | V | E2E `development ` |
| 3.8 | Outside selection navigation keys normal; Tab normal with no suggestions | V | V | Unit Tab/arrow native tests; E2E Escape passthrough |
| 4.1 | Distinct completion vs next-word vs autocorrection | V | V | Unit + E2E scenarios; active fields separated |
| 4.2 | `dev`→`development` suffix uncommitted visually distinct; Space→`development `; typing updates/dismisses | V | V | E2E + real screenshot with underlined suffix; unit continuation tests |
| 4.3 | Next-word predictions never auto-inserted by Space; explicit selection | V | V | E2E double-Space stays `I would like to  `; Tab/Enter chooses |
| 4.4 | `recieve`+Space→`receive ` when enabled & confidence threshold met | V | V | E2E; unit threshold/disabled tests |
| 4.5 | Space behaves normally when nothing active | V | V | E2E double space; unit empty-buffer native key test |
| 4.6 | All automatic acceptance behaviors configurable | F→V | V | F-04/F-07 fixed: `show_predictions_after_space`, `max_candidates`, independent typo/accent toggles; hidden inline completion never auto-accepted (F-32); GUI 119-check exercise covers every switch/combo/spin |
| 5.1 | Import large `.txt` datasets | V | V | 20 MB: 2,580,938 tokens, 6.82 s (378k tok/s), 21 MB RSS; CLI/GUI import tests (`final/bench_import.log`) |
| 5.2 | Learn vocab/frequencies/sequences/context/probabilities/expressions/sentence structures/style/terminology | V | V | Importer payload tables; unit import assertions; `photobioreactor` completion; per-batch top-N bound (`test_import_bounds_rare_ngram_explosion`) |
| 5.3 | Efficient incremental processing, no memory blowup/freeze | F→V | V | F-22 fixed: baseline 2.1 MB random text → 86 MB DB / >45 s rollback; final 1.7 MB / 0.12 s. 20 MB live-engine probes median 0.02 ms, max 0.86 ms |
| 5.4 | Combine imports with continuous learning | V | V | Unit forget-window/import + typing tests; E2E learning |
| 5.5 | Support user-generated training datasets (any UTF-8 text) | V | V | Plain `.txt` import; docs sample; cancellation rollback |
| 6.1 | Customizable global shortcut toggle | V | V | E2E shortcuts; unit hotkeys; GUI validation; config normalization test |
| 6.2 | Config app on/off switch | V | V | GUI functional switch test; E2E |
| 6.3 | Tray indicator/toggle where supported | P | P | `tray_functional.log` 11/11 exercises real GTK3 menu/icon/tooltip/settings cache; no StatusIcon host exists in container, so no visible system-tray integration |
| 6.4 | Clearly indicate active state | V | V | Tray tooltip/pixbuf tests; GUI status row; E2E status JSON |
| 6.5 | Instant activation/deactivation without restarting apps | V | V | E2E shortcut off→on restores completion, plus mid-composition disable/re-enable |
| 6.6 | Preserve settings/vocabulary/stats when disabled | V | V | Disable only gates; unit/E2E counts persist |
| 6.7 | Disabled stops predictions/suggestions/corrections/learning | V | V | E2E disabled passthrough; unit gate tests |
| 6.8 | Restore normal keyboard behavior immediately | V | V | E2E pass-through `hi`; unit disabled tests |
| 6.9 | Configure start at login | V | V | GUI autostart switch functional test; CLI `autostart` test |
| 6.10 | Global activation respects app exclusions | V | V | App exclusion gate independent of enabled; E2E add/remove; apps functional 9/9 |
| 7.1 | Searchable vocabulary manager: view/search/filter/sort/frequency/dates | F→V | V | Dataset date fixed (F-06); GUI 119-check suite; CLI 30-check suite; blocked-only words now searchable (F-24) |
| 7.2 | Delete single/multi, reset per-word stats, remove associations/context/correction prefs | V | V | Unit `delete_words`; GUI functional single/bulk; store cleanup tests |
| 7.3 | Block words separately; per language; base dictionary untouched when deleting stats | V | V | Unit tests; GUI dictionary/blocked tests; CLI search shows blocked |
| 7.4 | Time forgetting 5/15/30/60/custom reverses all recent learning incl. imports/corrections/ngrams | F→V | V | F-03 fixed (`lang` filter, counts, CLI); tests in `ForgetAndImportTests`; 20 MB forget 0.06 s |
| 7.5 | Exact rollback example 100+5→100; preserve older knowledge; immediate cache invalidation | V | V | Unit rollback tests (`test_forget_recent_rolls_back_counts_exactly`, `test_forget_recent_aggregates_mixed_import_and_typing_exactly`); `final/bench_forget.log` |
| 7.6 | Rollback without full rebuild; ledger deltas, no raw conversations | V | V | Event ledger design: compressed token/short-context/counter deltas only, no full sentences; pruning keeps counts; permission test |
| 7.7 | Private mode: predictions on, learning off; config/tray/shortcut | V | V | E2E private shortcut learns 0 vs normal 1; tray/GUI handlers |
| 8.1 | Configuration app: language selection/switching | F→V | V | F-23 fixed signal race; GUI checks including primary reorder and disabling alternate |
| 8.2 | Prediction/autocorrect/autocomplete/auto-accept/confidence/thresholds | F→V | V | F-04/F-07 fixed; every switch/combo/spin driven through real widgets |
| 8.3 | Keyboard shortcuts | V | V | GUI functional valid/invalid shortcut; E2E; config validation |
| 8.4 | Panel appearance/size/positioning | F→V | V | F-10 fixed; panel functional 10/10; E2E live `panel.size` 453→400 while composing |
| 8.5 | Training dataset import & management | F→V | V | F-06 date fixed; GUI import/cancel/remove; import failure/cancel rollback tests |
| 8.6 | Personal dictionary management | V | V | GUI add/remove/invalid rejection per language; CLI tests |
| 8.7 | Learned vocabulary/stats management | V | V | GUI search/reset/delete/bulk block checks; CLI search/sort |
| 8.8 | Recent learning deletion/custom durations | V | V | GUI forget; CLI `forget`, `--minutes`; unit validation |
| 8.9 | Learning prefs/private mode | V | V | GUI switches; E2E |
| 8.10 | Application-specific settings, whitelist/blacklist, terminal/editor exclusions | V | V | GUI add/remove; app_excluded unit; E2E exclusion; apps functional with real X11 app IDs |
| 8.11 | Import/export/reset/backup personal models; reset settings | V | V | Unit round trip/self-import guard/export permissions; GUI/CLI paths |
| 8.12 | Global activation/startup preferences | V | V | Assistant page switches; autostart GUI/CLI tests |
| 8.13 | Every feature independently enabled/disabled/customized | F→V | V | Independent toggles fixed (F-07); every switch/combo/spin/colour exercised in `final/gui_functional.log` |
| 9.1 | Clean native GTK4/Adwaita visual design, light/dark, hierarchy, no AI clichés | V | V | 10-page screenshots reviewed earlier; final key screenshots in `final/screenshots/` and `docs/screenshots/`; widget exercise passes |
| 9.2 | Sensible defaults, advanced separated, labels/descriptions/feedback | V | V | Defaults tests; Advanced page; toasts/status; external refresh and custom retention label checks |
| 10.1 | Near-instant predictions/corrections, no perceptible latency | V | V | Final typing median 0.139 ms, p95 0.541 ms, p99 0.702 ms, max 0.767 ms; warmed repeated max 1.077 ms vs 36.8 ms baseline; cold unique prefix 4.8–7.6 ms vs 7.5–15.1 ms baseline (`final/bench_prediction.txt`) |
| 10.2 | Minimal CPU/RAM, efficient algorithms | V | V | Benchmark process peak RSS 80.2 MB (baseline 87.1 MB); profile 243,759 calls / 0.150 s vs 350,637 / 0.190 s baseline; importer 21 MB |
| 10.3 | Incremental reversible learning, timestamped storage | V | V | Ledger/events; retention pruning invoked; memory stress: 97,119 key events, RSS +3.1 MB after warmup |
| 10.4 | Non-blocking background processing (imports/rollback) | F→V | V | F-05/F-22 fixed: rollback 0.06 s (20 MB), 0.12 s (2.1 MB random), 0.29 s (6.3 MB random); GUI import thread; live probes during import |
| 10.5 | Fast startup | V | V | Cold start 40.6 ms (single sample; baseline 35.9 ms); base models lazy + idle prewarm; startup test |
| 10.6 | Stable, graceful fallback on unsupported apps/failure | V | V | Engine per-key try/except returns False; panel fallback; engine init fallback; CLI clean errors; config fuzz total |
| 10.7 | Fully local/offline, no transmission/API | V | V | `security_scan.log`: no network imports in runtime; IBus/D-Bus only; no API keys/credentials |
| 10.8 | No unnecessary raw text; configurable retention | V | V | Compressed token/short-context deltas only (no full sentences); `history_days` pruning at startup/periodic/settings change; storage measured ~0.35 KB/committed word; files owner-only 0600/0700 |
| 10.9 | Learning/import/forgetting never interrupt typing | V | V | Live-engine probes during 20 MB import median 0.02 ms, max 0.86 ms; rollback 0.06–0.29 s bounded; mode switches/keystrokes continue (E2E) |
| 11.1 | Powerful without complicated, intelligent without intrusive, complete user control | V | V | Feature/UX review; 10 GUI pages; explicit limitations in README/final report |
| 12.1 | Editing already committed text adapts suggestions and replaces safely (e.g. `maman`→Backspace twice→`mam`→Space) | — | V | In-place edit via surrounding text + native DeleteSurroundingText; panel-only suggestions; Tab/arrows/Enter/click/Space; unit `InPlaceEditingTests`, adapter ordering test, real E2E checks 36–37; no relearn on trailing-space restore (F-33/F-34/F-42) |
| 12.2 | Context and cursor preservation: mid-word edits literal, no insertable predictions at word end, quiet cleared fields/blank sentence starts, context stops at sentence boundaries | — | V | `test_mid_word_typing_is_literal…`, `test_cursor_inside_existing_word…`, `test_clearing_field_hides_predictions`, `test_context_resets_at_sentence_boundary_and_quiet_start`; F-35 |
| 12.3 | French natural typing: elisions accent-corrected, valid words protected from silent accent changes | — | V | `l'ecole`→`l'école`; `je mange` untouched; panel still offers homographs; `test_french_elision_accent_autocorrection`, `test_valid_french_words_are_not_silently_accented`, E2E (F-36/F-38) |
| 12.4 | Capitalization intelligence: display-only auto-capitalization, quotes/brackets sentence start, English `i`→`I` | — | V | Extended `test_auto_capitalize_only_at_sentence_start`, `test_sentence_start_ignores_opening_quotes_and_brackets`, `test_english_pronoun_i_is_capitalized`, E2E `I ` (F-37/F-39/F-40) |
| 12.5 | Technical/non-prose fields pass through untouched | — | V | Numeric/phone/URL/email purposes no preedit/panel/no auto-accept; E2E F11 `42.5`→`42.5 `; F-33 |
| 12.6 | Learning quality: no double counting / quote punctuation pollution | — | V | `test_restoring_trailing_space_in_place_does_not_relearn_word`, `test_quoted_word_is_learned_without_surrounding_quotes`; F-42/F-43 |
| 12.7 | Configuration clarity/discoverability | — | V | Duplicate switches removed, completion labels clarified, colour picker only enabled for Grey-text style; GUI functional 119/119 (F-41) |
| 12.8 | Fast typing reliability | — | V | Real E2E 40/40 at 2 ms and 40/40 at 1 ms synthetic key delay; harness race fixed (`e2e_delay1.log`); F-45 |
| 13.1 | Prediction/autocorrection/personalization/learning architecture driven by statistical learning, not hardcoded linguistic rules | — | V | `prediction.py` rewritten to pooled/smoothed statistical LM; hardcoded alphabets/adjoining-key maps/language accent branches/English `i` literal removed (`0116cbb`, `d37b181`, `b03e77b`, `c0dd68e`); F-46/F-47/F-48; `ARCHITECTURE_REPORT.md` |
| 13.2 | Learn vocabulary, frequencies, contextual probabilities, word sequences, spelling patterns, casing, accents, correction preferences from data / imports / typing | — | V | Base `words(freq,caps,corpus)`, 2–4-grams, `aliases`, learned `alphabet`, char n-gram spelling model, order-pooled smoothed context model with recency; personal `word_case_stats`, accepted/rejected bias, n-grams; `StatisticalBaseModelTests`, `ImportSafetyTests`, eval metrics in §5.1 |
| 13.3 | Adapt to user's vocabulary/style/habits and imported corpora; imports + typed learning complement each other | — | P→V | Imported EN next-word top-5 .233→.257, FR base .253→.262; typed EN top-5 .210→.217; import weight/recency configurable; small FR imported/typed top-5 trade-offs disclosed in `ARCHITECTURE_REPORT.md` §5.2 |
| 13.4 | Generalize to unseen words/expressions/situations, not predefined exceptions | — | V | Invented `zorglubé`/`Zephyrix` import test (`test_generalizes_accent_and_capitalization_to_unseen_imported_words`); held-out Gutenberg evaluation; generic Unicode folding/compact keys and learned alphabet edits |
| 13.5 | Learn from accepted/rejected/manually corrected suggestions; distinguish intentional choices from typos; continuous learning with exact deletion/time forgetting | — | V | Posterior no-change hypothesis, OOV floor, valid-word protection; `test_rejected_correction_teaches_and_stops`, accepted bias tests, `test_case_statistics_are_learned_and_rolled_back`; `bench_forget.log`: 3.1M-token import rolled back in 0.06 s, old counts preserved |
| 13.6 | Improve pretraining of `.txt` datasets: context extraction, n-grams, smoothing, frequency/recency weighting, spelling similarity, large-file efficiency, offline | — | V | Full 50k frequency lists + 16 Gutenberg books; count pooling, Witten-Bell interpolation, recency weighting, char trigram spelling model; 8 MB import 368,760 tok/s, 20 MB 371,551 tok/s, importer RSS 21 MB, live probes median 0.02 ms; `bench_import.log`, `bench_forget.log` |
| 13.7 | Personalized dataset generation assistant: dedicated config section with configurable language/size/preferences, engineered copyable prompt (interview first, natural diverse text, statistically useful, clean `.txt`), clear instructions | — | V | `linuxboard/dataset_prompt.py` + Training data section; language/size/profession/interests/style/switches; live preview + Copy prompt + 4-step instructions; `tests/test_dataset_prompt.py` (4), GUI functional 127/127, `architecture/dataset_prompt_sample.txt`; F-51 |
| 13.8 | Preserve privacy/security: offline, no interception/keylogging/synthetic input/clipboard text insertion, password/private protections, no typed-text transmission | — | V | `architecture/security_scan.log`: no network imports; clipboard use only GUI user-requested Copy prompt (not insertion); E2E password/private/number checks pass in `architecture/e2e.log`/`e2e_delay1.log` |
| 13.9 | Measure prediction/autocorrection accuracy, false correction, keystroke savings, latency, CPU/memory before/after on independent data; reproducible evidence; no regressions | — | V | `intelligence_baseline/eval.txt` vs `architecture/evaluate_intelligence_after.*`; 133 unit, 127 GUI, 30 CLI, 10 panel, 11 tray, 9 apps, E2E 2 ms + 1 ms; benchmarks show latency/RSS trade-offs disclosed in `ARCHITECTURE_REPORT.md` §6 |

| 14.1 | Thorough internet research: statistical LM/smoothing, contextual/adaptive learning, multilingual tokenization/segmentation, Unicode/diacritics/RTL, spelling correction, personalization, efficient algorithms; compare approaches empirically | — | V | `audit/RESEARCH.md` with citations (UAX#29/#15/#9, ICU, SentencePiece, Chen & Goodman, Kneser-Ney, Brants, Norvig, SymSpell, Witten-Bell, LinuxBoard); `compare_smoothing.py`, `ablation_components.py`, `evaluate_corpus_quality.py`, `evaluate_scaling.py` results in `evidence/universal/` |
| 14.2 | English only default; remove French from default install without deleting existing personal data; users create/import/configure/switch/remove languages in configuration app | — | V | `config.DEFAULTS` languages ["en"]; `base_fr.db` moved to test fixture only; install test only `base_en.db`; GUI language manager add/form/profile/delete + tests 133/133; CLI `language list/add/set/remove [--purge]`; import auto-enables; deleting language preserves other data; F-52 |
| 14.3 | Learn any language from `.txt` imports without source changes/rules: alphabets/writing systems, spaced/no-space, RTL, combining/diacritics, morphology/compounds, punctuation/capitalization/no-case, code-switching | — | V | Unicode grapheme/word/continuous tokenizer + corpus-profiled mode; `EmptyBaseModel`; engine continuous direct commit; tests Hindi/Thai/Arabic/Chinese/mixed; universal evaluation 14 languages import-only; F-52/53/55/56 |
| 14.4 | Fundamentally improve statistical intelligence: vocabulary/morphology/spelling/context/associations/casing corrections; combine modeling techniques; small & large datasets; performance/memory/storage; continuous learning, deletion, exact forgetting, private/offline | — | V | Pooled Witten-Bell n-gram model + skip-gram + char spelling model + casing + correction bias + recency + grapheme tokens; smoothing comparison/ablation; learning curve & large scaling (top5 gains, latency ~0.09ms); unit 143; rollback tests/bench; no network |
| 14.5 | Redesign dataset assistant for any language: interview dialect/region/profession/interests/vocab/habits/situations; native vocabulary frequency, grammar, morphology, expressions, idioms/regional, formal/informal, punctuation/orthography, associations, technical/everyday, language subtleties; avoid repetition/uniform/rare-heavy/word lists; multi-batch; experimental verification | — | V | `dataset_prompt.py` adaptive brief; 8 prompt tests; corpus-quality experiment (`evidence/universal/corpus_quality_experiment.*`) proves natural varied text beats word list/repetitive/shuffled/rare-heavy/low-diversity; GUI functional prompt copy/profile test; limitation: third-party AI compliance not offline testable |
| 14.6 | Implement/optimize/validate across English, French, Arabic, Chinese, Japanese, Korean, Hindi, Thai, Swahili, Turkish, German and others; measure prediction/correction/false corrections/keystrokes/learning/generalization/latency/CPU/RAM/storage; compare architectures; independent no-leakage data; no regressions; git commits/tests/benchmarks/evidence | — | V | `audit/UNIVERSAL_REPORT.md`; 14-language Tatoeba train/eval disjoint with hashes, import-only; `evidence/universal/results.*`, scaling/smoothing/ablation/corpus quality; unit 143/GUI 133/CLI 30/panel 10/tray 11/apps 9/E2E 2ms+1ms; limitations explicitly documented |
| 14.7 | Mandatory evidence: objective reproducible logs, comparative benchmarks, research refs, commits, commands; demonstrate genuine learning not hidden rules; demonstrate prompt useful; never fabricate/weaken/hide; document limitations | — | V | `RESEARCH.md`, `UNIVERSAL_REPORT.md`, `evidence/universal/`, `data/multilingual/manifest.json` hashes, scripts and exact commands; limitations section covers no dictionary segmentation, small-corpus accuracy, RTL visual overlay, third-party AI prompt not executed offline |

## Verification summary (final evidence)

| Suite / benchmark | Result | Evidence |
|---|---|---|
| Unit + adapter tests (universal phase final) | **143 passed** | `evidence/universal/unittest.log` |
| Real desktop E2E (GTK4 + IBus + Xvfb + openbox) | **all checks passed** | `evidence/universal/e2e.log`, `e2e_delay1.log` |
| Real desktop E2E at 1 ms key delay | **all checks passed** | `evidence/universal/e2e_delay1.log` |
| GUI functional (real GTK4 window, language manager + dataset assistant) | **133 checks passed** | `evidence/universal/gui_functional.log` |
| Universal held-out evaluation (14 languages, import-only) | see `UNIVERSAL_REPORT.md` | `evidence/universal/results.{txt,json}` |
| Corpus quality / smoothing / ablation / scaling experiments | see `RESEARCH.md` | `evidence/universal/*.json,txt` |
| CLI / panel / tray / apps functional | **30 / 10 / 11 / 9 passed** | `evidence/architecture/*_functional.log` |
| Typing benchmark (architecture phase) | median 0.245 ms, p95 1.674, p99 1.979, max 2.011 ms; RSS 97.4 MB | `evidence/architecture/bench_prediction.txt` |
| Import benchmark | 368,760–371,551 tok/s, importer RSS 21 MB, live median 0.02 ms | `evidence/architecture/bench_import.log` |
| Rollback benchmark | `forget_recent(300)` 0.06 s, exact restore | `evidence/architecture/bench_forget.log` |
| Held-out intelligence evaluation | before/after tables; elapsed 31.7 s; peak RSS 136.7 MB | `evidence/intelligence_baseline/eval.txt`, `evidence/architecture/evaluate_intelligence_after.*` |
| Security scan | no network modules; user-requested prompt copy only; no synthetic input | `evidence/architecture/security_scan.log` |
| Prior-phase suites (historical) | Unit 125 / GUI 119 / E2E 40 / CLI 30 / panel 10 / tray 11 / apps 9 | `evidence/final/` |
