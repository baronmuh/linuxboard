# Requirements checklist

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
| 2.6 | Context-aware spelling & accent correction (EN/FR) | V | V | `etre`/`recu`→`être`/`reçu`; `resume` context; unit tests |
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
| 4.6 | All automatic acceptance behaviors configurable | F→V | V | F-04/F-07 fixed: `show_predictions_after_space`, `max_candidates`, independent typo/accent toggles; GUI 116-check exercise covers every switch/combo/spin |
| 5.1 | Import large `.txt` datasets | V | V | 20 MB: 2,580,938 tokens, 6.77 s (381k tok/s), 21 MB RSS; CLI/GUI import tests (`final/bench_import.log`) |
| 5.2 | Learn vocab/frequencies/sequences/context/probabilities/expressions/sentence structures/style/terminology | V | V | Importer payload tables; unit import assertions; `photobioreactor` completion; per-batch top-N bound (`test_import_bounds_rare_ngram_explosion`) |
| 5.3 | Efficient incremental processing, no memory blowup/freeze | F→V | V | F-22 fixed: baseline 2.1 MB random text → 86 MB DB / >45 s rollback; final 1.7 MB / 0.13 s. 20 MB live-engine probes median 0.02 ms, max 0.97 ms |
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
| 7.1 | Searchable vocabulary manager: view/search/filter/sort/frequency/dates | F→V | V | Dataset date fixed (F-06); GUI 116-check suite; CLI 30-check suite; blocked-only words now searchable (F-24) |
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
| 10.1 | Near-instant predictions/corrections, no perceptible latency | V | V | Final typing median 0.124 ms, p95 0.604 ms, p99 0.759 ms, max 0.814 ms; warmed repeated max 1.02 ms vs 36.8 ms baseline; cold unique prefix 5–7 ms vs 6.7–15.1 ms baseline (`final/bench_prediction.txt`) |
| 10.2 | Minimal CPU/RAM, efficient algorithms | V | V | Benchmark process peak RSS 80.4 MB (baseline 87.1 MB); profile 239,679 calls / 0.147 s vs 350,637 / 0.190 s baseline; importer 21 MB |
| 10.3 | Incremental reversible learning, timestamped storage | V | V | Ledger/events; retention pruning invoked; memory stress: 97,119 key events, RSS +1.8 MB after warmup |
| 10.4 | Non-blocking background processing (imports/rollback) | F→V | V | F-05/F-22 fixed: rollback 0.06 s (20 MB), 0.13 s (2.1 MB random), 0.30 s (6.3 MB random); GUI import thread; live probes during import |
| 10.5 | Fast startup | V | V | Cold start 42.8 ms (single sample; baseline 35.9 ms); base models lazy + idle prewarm; startup test |
| 10.6 | Stable, graceful fallback on unsupported apps/failure | V | V | Engine per-key try/except returns False; panel fallback; engine init fallback; CLI clean errors; config fuzz total |
| 10.7 | Fully local/offline, no transmission/API | V | V | `security_scan.log`: no network imports in runtime; IBus/D-Bus only; no API keys/credentials |
| 10.8 | No unnecessary raw text; configurable retention | V | V | Compressed token/short-context deltas only (no full sentences); `history_days` pruning at startup/periodic/settings change; storage measured ~0.35 KB/committed word; files owner-only 0600/0700 |
| 10.9 | Learning/import/forgetting never interrupt typing | V | V | Live-engine probes during 20 MB import median 0.02 ms, max 0.97 ms; rollback 0.06–0.30 s bounded; mode switches/keystrokes continue (E2E) |
| 11.1 | Powerful without complicated, intelligent without intrusive, complete user control | V | V | Feature/UX review; 10 GUI pages; explicit limitations in README/final report |

## Verification summary (final evidence)

| Suite / benchmark | Result | Evidence |
|---|---|---|
| Unit + adapter tests | **104 passed** | `evidence/final/unittest.log` |
| Real desktop E2E (GTK4 + IBus + Xvfb + openbox) | **33 checks passed** | `evidence/final/e2e.log` |
| GUI functional (real GTK4 window, all controls) | **116 checks passed** | `evidence/final/gui_functional.log` |
| CLI functional (every subcommand) | **30 checks passed** | `evidence/final/cli_functional.log` |
| X11 panel functional | **10 checks passed** | `evidence/final/panel_functional.log` |
| Tray functional | **11 checks passed** | `evidence/final/tray_functional.log` |
| Focused-app X11 functional | **9 checks passed** | `evidence/final/apps_functional.log` |
| Typing benchmark | median 0.124 ms, p99 0.759 ms, max 0.814 ms | `evidence/final/bench_prediction.txt` |
| 20 MB import | 381,213 tok/s, 21 MB RSS, live max 0.97 ms | `evidence/final/bench_import.log` |
| 20 MB timeout rollback | 0.06 s | `evidence/final/bench_forget.log` |
| High-diversity scaling | 2.1 MB → 1.7 MB/0.13 s; 6.3 MB → 3.6 MB/0.30 s | `evidence/final/import_scaling_2mb.log`, `_6mb.log` |
| Memory stress (12k words / 97k keys) | median 0.139 ms, RSS +1.8 MB after warmup | `evidence/final/stress_typing_memory.log` |
| Security scan | no network/synthetic-input/clipboard APIs; private modes | `evidence/final/security_scan.log` |
